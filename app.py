import os, sqlite3, hashlib, shutil, threading, queue, tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageOps
import imagehash
import cv2

HOME=Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"SmartMediaDuplicateFinder"
HOME.mkdir(parents=True,exist_ok=True)
IMAGES={".jpg",".jpeg",".png",".webp",".bmp",".tif",".tiff",".gif"}
VIDEOS={".mp4",".mov",".avi",".mkv",".m4v",".wmv",".webm",".3gp"}
RESERVE=20*1024**3

def connect():
    db=sqlite3.connect(HOME/"index.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY,size INTEGER,mtime INTEGER,kind TEXT,sha TEXT,visual TEXT)")
    return db

def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def fingerprint(p,kind):
    if kind=="image":
        with Image.open(p) as im:
            return str(imagehash.phash(ImageOps.exif_transpose(im).convert("RGB")))
    cap=cv2.VideoCapture(str(p))
    try:
        count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if count<1: return ""
        hashes=[]
        for fraction in (.1,.5,.9):
            cap.set(cv2.CAP_PROP_POS_FRAMES,int((count-1)*fraction))
            ok,frame=cap.read()
            if not ok: return ""
            hashes.append(str(imagehash.phash(Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))))
        return ":".join(hashes)
    finally: cap.release()

def distance(a,b):
    x,y=a.split(":"),b.split(":")
    if len(x)!=len(y): return 999
    return sum((int(i,16)^int(j,16)).bit_count() for i,j in zip(x,y))/len(x)

class App:
    def __init__(self):
        self.root=tk.Tk()
        self.root.title("Smart Media Duplicate Finder | Review only")
        self.root.geometry("1100x700")
        self.root.configure(bg="#20242c")
        self.q=queue.Queue()
        self.stop=threading.Event()
        self.worker=None
        self.folders=[]
        self.report=[]
        bar=tk.Frame(self.root,bg="#20242c")
        bar.pack(fill="x")
        for label,cmd in [("Add folder",self.add),("Clear folders",self.clear),("Scan folders",self.scan),("Stop",self.stop.set),("Compare all indexed files",self.compare),("Export report",self.export)]:
            ttk.Button(bar,text=label,command=cmd).pack(side="left",padx=4,pady=8)
        self.list=tk.Listbox(self.root,height=5,bg="#303640",fg="white")
        self.list.pack(fill="x",padx=10)
        self.cloud=tk.BooleanVar(value=False)
        tk.Checkbutton(self.root,text="Allow cloud-only downloads (may consume disk space)",variable=self.cloud,bg="#20242c",fg="white",selectcolor="#303640").pack(anchor="w")
        self.threshold=tk.IntVar(value=8)
        tk.Label(self.root,text="Visual hash distance (lower = stricter)",bg="#20242c",fg="white").pack(anchor="w")
        tk.Scale(self.root,from_=0,to=12,orient="horizontal",variable=self.threshold,bg="#20242c",fg="white",highlightthickness=0).pack(anchor="w")
        self.log=tk.Text(self.root,bg="#15191f",fg="white",wrap="word")
        self.log.pack(fill="both",expand=True,padx=10,pady=10)
        self.root.after(100,self.poll)
    def poll(self):
        for _ in range(100):
            try: line=self.q.get_nowait()
            except queue.Empty: break
            self.log.insert("end",line+"\n")
            self.log.see("end")
        self.root.after(100,self.poll)
    def add(self):
        p=filedialog.askdirectory()
        if p and p not in self.folders:
            self.folders.append(p);self.list.insert("end",p)
    def clear(self):
        self.folders.clear();self.list.delete(0,"end")
    def launch(self,fn):
        if self.worker and self.worker.is_alive(): return
        self.stop.clear()
        def run():
            try: fn()
            except Exception as e: self.q.put("ERROR: "+str(e))
            finally: self.q.put("Finished or stopped.")
        self.worker=threading.Thread(target=run,daemon=True);self.worker.start()
    def scan(self):
        folders=list(self.folders);cloud=self.cloud.get()
        if not folders: return
        if cloud and not messagebox.askyesno("Cloud downloads","Cloud files may download and remain on disk. Continue with a small folder?"): return
        def work():
            with connect() as db:
                for folder in folders:
                    for root,dirs,files in os.walk(folder,followlinks=False):
                        dirs[:]=[d for d in dirs if not (Path(root)/d).is_symlink()]
                        for name in files:
                            if self.stop.is_set(): return
                            p=Path(root)/name
                            if p.suffix.lower() not in IMAGES|VIDEOS or p.is_symlink(): continue
                            try:
                                st=p.stat()
                                attrs=getattr(st,"st_file_attributes",0)
                                remote=bool(attrs & (0x1000|0x40000|0x400000))
                                if remote and not cloud:
                                    self.q.put("Cloud skipped: "+str(p));continue
                                if remote and shutil.disk_usage(p.parent).free-st.st_size<RESERVE:
                                    self.q.put("Stopped: cloud download could breach 20 GB reserve.");return
                                old=db.execute("SELECT size,mtime,visual FROM media WHERE path=?",(str(p),)).fetchone()
                                if old and old[:2]==(st.st_size,st.st_mtime_ns) and old[2]: continue
                                kind="image" if p.suffix.lower() in IMAGES else "video"
                                sha=digest(p)
                                try: visual=fingerprint(p,kind)
                                except Exception as e:
                                    visual="";self.q.put("Visual unavailable: "+str(p)+" "+str(e))
                                after=p.stat()
                                if (after.st_size,after.st_mtime_ns)!=(st.st_size,st.st_mtime_ns): continue
                                db.execute("INSERT OR REPLACE INTO media VALUES(?,?,?,?,?,?)",(str(p),st.st_size,st.st_mtime_ns,kind,sha,visual))
                                db.commit();self.q.put("Indexed: "+str(p))
                            except Exception as e: self.q.put("Skipped: "+str(p)+" "+str(e))
        self.launch(work)
    def compare(self):
        threshold=self.threshold.get()
        def work():
            with connect() as db: rows=db.execute("SELECT * FROM media").fetchall()
            valid=[]
            for r in rows:
                try:
                    s=Path(r[0]).stat()
                    if (s.st_size,s.st_mtime_ns)==(r[1],r[2]): valid.append(r)
                except OSError: pass
            groups={}
            for r in valid: groups.setdefault((r[1],r[4]),[]).append(r)
            report=[]
            for g in groups.values():
                if len(g)>1: report.append("EXACT GROUP:\n"+"\n".join(r[0] for r in g))
            for i,a in enumerate(valid):
                if self.stop.is_set(): break
                if not a[5]: continue
                for b in valid[i+1:]:
                    if self.stop.is_set(): break
                    if a[3]!=b[3] or not b[5] or a[4]==b[4]: continue
                    d=distance(a[5],b[5])
                    if d<=threshold: report.append(f"POSSIBLE VISUAL MATCH (distance {d:.1f}):\n{a[0]}\n{b[0]}")
            self.report=report
            self.q.put(f"{len(report)} findings. Export full report. No files changed.")
            for line in report[:100]: self.q.put(line)
        self.launch(work)
    def export(self):
        p=filedialog.asksaveasfilename(defaultextension=".txt")
        if p: Path(p).write_text("\n\n".join(self.report),encoding="utf-8")
if __name__=="__main__":
    App().root.mainloop()
