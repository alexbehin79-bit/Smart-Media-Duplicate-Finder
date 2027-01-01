import os, sqlite3, hashlib, shutil, threading, queue, tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageOps, ImageTk
import csv, datetime, subprocess
from send2trash import send2trash
import imagehash
from pillow_heif import register_heif_opener
register_heif_opener()
import cv2

HOME=Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"SmartMediaDuplicateFinder"
HOME.mkdir(parents=True,exist_ok=True)
IMAGES={".jpg",".jpeg",".png",".webp",".bmp",".tif",".tiff",".gif",".heic",".heif",".avif",".ico",".jfif",".jpe",".dib",".ppm",".pgm",".pbm",".psd",".dng",".cr2",".cr3",".nef",".arw",".raf",".rw2",".orf"}
VIDEOS={".mp4",".mov",".avi",".mkv",".m4v",".wmv",".webm",".3gp",".mts",".m2ts",".mpeg",".mpg",".ts",".flv",".vob",".asf",".ogv",".3g2",".mxf"}
PDF={".pdf"}
WORD={".doc",".docx",".docm",".dot",".dotx",".rtf",".odt"}
EXCEL={".xls",".xlsx",".xlsm",".xlsb",".xlt",".xltx",".csv",".ods",".tsv"}
SLIDES={".ppt",".pptx",".pptm",".odp",".pps",".ppsx"}
DOCUMENTS=PDF|WORD|EXCEL|SLIDES|{".txt",".md",".pages",".numbers",".key"}
AUDIO={".mp3",".wav",".flac",".aac",".m4a",".ogg",".wma",".opus",".aiff"}
ARCHIVES={".zip",".rar",".7z",".tar",".gz",".bz2",".xz"}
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
        self.root.title("Smart Media Duplicate Finder V5.1")
        self.root.geometry("1320x850")
        self.root.minsize(1000,650)
        self.root.option_add("*Font",("Segoe UI",10))
        self.root.configure(bg="#101827")
        style=ttk.Style(self.root);style.theme_use("clam")
        style.configure(".",background="#182335",foreground="#e7edf7",font=("Segoe UI",10))
        style.configure("TButton",background="#293b52",foreground="white",padding=(12,9),borderwidth=0)
        style.map("TButton",background=[("active","#3b526e")])
        style.configure("Accent.TButton",background="#087eae",foreground="white",font=("Segoe UI",10,"bold"))
        style.map("Accent.TButton",background=[("active","#159bcc")])
        style.configure("Danger.TButton",background="#a43b4c",foreground="white")
        style.configure("TNotebook",background="#101827",borderwidth=0)
        style.configure("TNotebook.Tab",padding=(16,12),background="#243247",foreground="#c5d3e5")
        style.map("TNotebook.Tab",background=[("selected","#087eae")],foreground=[("selected","white")])
        style.configure("Treeview",background="#182335",fieldbackground="#182335",foreground="#e7edf7",rowheight=34,borderwidth=0)
        style.map("Treeview",background=[("selected","#126b95")],foreground=[("selected","white")])
        style.configure("Treeview.Heading",background="#293b52",foreground="white",font=("Segoe UI",10,"bold"),padding=8)
        style.configure("TEntry",fieldbackground="#101827",foreground="white")
        style.map("TCombobox",fieldbackground=[("readonly","#243247")],foreground=[("readonly","white")])
        style.configure("Horizontal.TProgressbar",background="#35c4a0",troughcolor="#243247")
        header=tk.Frame(self.root,bg="#101827");header.pack(fill="x",padx=22,pady=(16,8))
        tk.Label(header,text="SMART MEDIA",font=("Segoe UI",23,"bold"),fg="#f2f6ff",bg="#101827").pack(side="left")
        tk.Label(header,text="  /  Duplicate Finder",font=("Segoe UI",16),fg="#90a9c5",bg="#101827").pack(side="left")
        tk.Label(header,text="V5.1  •  LOCAL WORKSPACE",fg="#35c4a0",bg="#101827").pack(side="right")
        footer=tk.Frame(self.root,bg="#101827");footer.pack(side="bottom",fill="x",padx=20,pady=10)
        tk.Label(footer,text="Developed and Designed by Alex Behin",fg="#9eb3cd",bg="#101827",font=("Segoe UI",10,"bold")).pack(side="left")
        self.status=tk.StringVar(value="Ready")
        tk.Label(footer,textvariable=self.status,fg="#35c4a0",bg="#101827").pack(side="right")
        self.progress=ttk.Progressbar(self.root,mode="indeterminate");self.progress.pack(side="bottom",fill="x",padx=20)
        self.q=queue.Queue()
        self.stop=threading.Event()
        self.worker=None
        self.folders=[]
        self.report=[]
        self.findings=[]
        self.photos=[]
        bar=tk.Frame(self.root,bg="#20242c")
        bar.pack(fill="x")
        for label,cmd in [("Add folder",self.add),("Clear folders",self.clear),("Scan folders",self.scan),("Stop",self.stop.set),("Compare all indexed files",self.compare),("Export report",self.export),("Rename files",self.rename_window)]:
            ttk.Button(bar,text=label,command=cmd,style="Accent.TButton" if label in ("Scan folders","Rename files") else "TButton").pack(side="left",padx=4,pady=8)
        self.list=tk.Listbox(self.root,height=3,bg="#303640",fg="white")
        self.list.pack(fill="x",padx=10)
        self.cloud=tk.BooleanVar(value=False)
        tk.Checkbutton(self.root,text="Allow cloud-only downloads (may consume disk space)",variable=self.cloud,bg="#20242c",fg="white",selectcolor="#303640").pack(anchor="w")
        self.threshold=tk.IntVar(value=8)
        tk.Label(self.root,text="Visual hash distance (lower = stricter)",bg="#20242c",fg="white").pack(anchor="w")
        tk.Scale(self.root,from_=0,to=12,orient="horizontal",variable=self.threshold,bg="#20242c",fg="white",highlightthickness=0).pack(anchor="w")
        self.tabs=ttk.Notebook(self.root)
        self.tabs.pack(fill="both",expand=True,padx=10,pady=10)
        self.pages={}
        self.trees={}
        self.rows={}
        for title in ("Dashboard","Duplicate Photos","Duplicate Videos","Similar Files","Reports","Scan Log"):
            page=ttk.Frame(self.tabs);self.tabs.add(page,text=title);self.pages[title]=page
        self.stats=tk.StringVar(value="Select a folder and scan. Then compare indexed files.")
        dash=self.pages["Dashboard"]
        ttk.Label(dash,text="Your media overview",font=("Segoe UI",22,"bold")).pack(anchor="w",padx=20,pady=(20,5))
        ttk.Label(dash,text="Scan a folder, compare your library, then review extra copies.").pack(anchor="w",padx=20)
        cards=tk.Frame(dash,bg="#182335");cards.pack(fill="x",padx=15,pady=20)
        self.metrics=[]
        for title,color in (("INDEXED FILES","#73b8ff"),("INDEXED SIZE","#b6a4ff"),("EXACT EXTRA COPIES","#ffbf69"),("POTENTIAL SAVINGS","#35c4a0"),("SIMILAR PAIRS","#f2a5cc")):
            card=tk.Frame(cards,bg="#243247",padx=12,pady=18);card.pack(side="left",fill="both",expand=True,padx=5)
            tk.Label(card,text=title,bg="#243247",fg="#c5d3e5",font=("Segoe UI",9,"bold")).pack(anchor="w")
            var=tk.StringVar(value="0");self.metrics.append(var)
            tk.Label(card,textvariable=var,bg="#243247",fg=color,font=("Segoe UI",23,"bold")).pack(anchor="w")
        actions=ttk.Frame(dash);actions.pack(fill="x",padx=20,pady=10)
        for title,cmd in (("1  Add folder",self.add),("2  Scan media",self.scan),("3  Find duplicates",self.compare),("Rename media",self.rename_window)):
            ttk.Button(actions,text=title,command=cmd,style="Accent.TButton").pack(side="left",padx=5)
        ttk.Label(dash,text="Review results",font=("Segoe UI",15,"bold")).pack(anchor="w",padx=20,pady=(15,5))
        links=ttk.Frame(dash);links.pack(fill="x",padx=20)
        for title in ("Duplicate Photos","Duplicate Videos","Similar Files","Reports"):
            ttk.Button(links,text=title,command=lambda t=title:self.tabs.select(self.pages[t])).pack(side="left",padx=5)
        ttk.Label(dash,textvariable=self.stats,wraplength=1100).pack(anchor="w",padx=20,pady=15)
        ttk.Button(self.pages["Reports"],text="Open Windows Recycle Bin (restore files)",command=lambda:subprocess.Popen(["explorer.exe","shell:RecycleBinFolder"])).pack(pady=10)
        ttk.Button(self.pages["Reports"],text="Export CSV report",command=self.export_csv).pack(pady=10)
        ttk.Button(self.pages["Reports"],text="Export text report",command=self.export).pack(pady=10)
        for title in ("Duplicate Photos","Duplicate Videos","Similar Files"):
            page=self.pages[title]
            tree=ttk.Treeview(page,columns=("match","a","b","size"),show="headings",selectmode="extended")
            for col,label,width in (("match","Match",110),("a","File A",320),("b","File B",320),("size","Size B",100)):
                tree.heading(col,text=label);tree.column(col,width=width)
            scroll=ttk.Scrollbar(page,orient="vertical",command=tree.yview);tree.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right",fill="y");tree.pack(fill="both",expand=True)
            self.trees[title]=tree
            tree.bind("<Double-1>",lambda e,t=title:self.preview(t))
            controls=ttk.Frame(page);controls.pack(fill="x",pady=5)
            ttk.Button(controls,text="Review selected pair",command=lambda t=title:self.preview(t)).pack(side="left")
            ttk.Button(controls,text="Thumbnail gallery",command=lambda t=title:self.gallery(t)).pack(side="left")
            if title!="Similar Files":
                ttk.Button(controls,text="Auto select extra copies",command=lambda t=title:self.trees[t].selection_set(self.trees[t].get_children())).pack(side="left")
                ttk.Button(controls,text="Deselect all",command=lambda t=title:self.trees[t].selection_remove(self.trees[t].selection())).pack(side="left")
                ttk.Button(controls,text="Delete selected extras (Recycle Bin)",style="Danger.TButton",command=lambda t=title:self.delete_selected(t)).pack(side="left")
        self.log=tk.Text(self.pages["Scan Log"],bg="#15191f",fg="white",wrap="word")
        self.log.pack(fill="both",expand=True)
        self.refresh_stats()
        self.root.after(100,self.poll)
    def poll(self):
        for _ in range(100):
            try: line=self.q.get_nowait()
            except queue.Empty: break
            if line=="Finished or stopped.":
                self.refresh_stats();self.progress.stop();self.status.set("Ready - operation finished or stopped")
            if isinstance(line,tuple) and line[0]=="results":
                self.show_results(line[1]);continue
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
        self.status.set("Working…");self.progress.start(12)
        def run():
            try: fn()
            except Exception as e: self.q.put("ERROR: "+str(e))
            finally: self.q.put("Finished or stopped.")
        self.worker=threading.Thread(target=run,daemon=True);self.worker.start()
    def scan(self):
        folders=list(self.folders);cloud=self.cloud.get()
        self.tabs.select(self.pages["Scan Log"])
        if not folders: return
        if cloud and not messagebox.askyesno("Cloud downloads","Cloud files may download and remain on disk. Continue with a small folder?"): return
        def work():
            with connect() as db:
                for folder in folders:
                    for root,dirs,files in os.walk(folder,followlinks=False):
                        dirs[:]=[d for d in dirs if d!=".SmartMediaQuarantine" and not (Path(root)/d).is_symlink()]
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
            findings=[]
            for g in groups.values():
                if len(g)>1:
                    report.append("EXACT GROUP:\n"+"\n".join(r[0] for r in g))
                    for b in g[1:]: findings.append(("Exact",g[0],b,100.0))
            for i,a in enumerate(valid):
                if self.stop.is_set(): break
                if not a[5]: continue
                for b in valid[i+1:]:
                    if self.stop.is_set(): break
                    if a[3]!=b[3] or not b[5] or a[4]==b[4]: continue
                    d=distance(a[5],b[5])
                    if d<=threshold:
                        report.append(f"POSSIBLE VISUAL MATCH (distance {d:.1f}):\n{a[0]}\n{b[0]}")
                        findings.append(("Similar",a,b,100*(1-d/64)))
            self.report=report
            self.q.put(("results",findings))
            self.q.put(f"{len(report)} findings. Export full report. No files changed.")
            for line in report[:100]: self.q.put(line)
        self.launch(work)
    def rename_window(self):
        if self.worker and self.worker.is_alive():
            messagebox.showwarning("Busy","Stop the current operation first.");return
        win=tk.Toplevel(self.root);win.title("Universal file renamer");win.geometry("1150x650")
        win.transient(self.root);win.grab_set()
        paths=[]
        prefix=tk.StringVar(value="alex");start=tk.StringVar(value="1");digits=tk.StringVar(value="3")
        single=tk.StringVar()
        media_filter=tk.StringVar(value="All files")
        recursive=tk.BooleanVar(value=False)
        custom=tk.StringVar()
        bar=ttk.Frame(win);bar.pack(fill="x",pady=8)
        tree=ttk.Treeview(win,columns=("old","new"),show="headings",selectmode="extended")
        for c,t in (("old","Current file"),("new","New filename")):
            tree.heading(c,text=t);tree.column(c,width=440)
        def valid_name(name):
            import re
            return bool(name and not any(c in '<>:"/\\\\|?*' or ord(c)<32 for c in name) and not name.endswith((" ",".")) and name.split(".")[0].upper() not in {"CON","PRN","AUX","NUL",*[f"COM{i}" for i in range(1,10)],*[f"LPT{i}" for i in range(1,10)]})
        def active_paths():
            allowed={"Photos only":IMAGES,"Videos only":VIDEOS,"All media":IMAGES|VIDEOS,"PDF":PDF,"Word":WORD,"Excel":EXCEL,"PowerPoint":SLIDES,"Documents":DOCUMENTS,"Audio":AUDIO,"Archives":ARCHIVES}.get(media_filter.get())
            if media_filter.get()=="Custom extensions":
                allowed={("."+x.strip().lower().lstrip(".")) for x in custom.get().replace(";",",").split(",") if x.strip()}
            return [p for p in paths if allowed is None or p.suffix.lower() in allowed]
        def plan():
            selected=active_paths()
            n=int(start.get());width=int(digits.get())
            if n<0 or not 1<=width<=12:raise ValueError("Invalid start or digit count")
            result=[]
            for i,p in enumerate(selected):
                stem=single.get().strip() if len(selected)==1 and single.get().strip() else prefix.get()+str(n+i).zfill(width)
                if not valid_name(stem):raise ValueError("Invalid filename: "+stem)
                result.append((p,p.with_name(stem+p.suffix)))
            return result
        def preview():
            tree.delete(*tree.get_children())
            try:
                for p,q in plan():tree.insert("","end",values=(str(p),q.name))
            except Exception as e:messagebox.showerror("Invalid settings",str(e),parent=win)
        def add(items):
            for x in items:
                p=Path(x)
                if p.is_file() and p not in paths:paths.append(p)
            preview()
        def folder():
            d=filedialog.askdirectory(parent=win)
            if d:
                root=Path(d)
                items=root.rglob("*") if recursive.get() else root.iterdir()
                add(sorted((p for p in items if p.is_file() and ".SmartMediaQuarantine" not in p.parts),key=lambda p:str(p).lower()))
        ttk.Button(bar,text="Choose files",command=lambda:add(filedialog.askopenfilenames(parent=win))).pack(side="left")
        ttk.Button(bar,text="Find files in folder",command=folder).pack(side="left")
        ttk.Button(bar,text="Clear",command=lambda:(paths.clear(),preview())).pack(side="left")
        filters=ttk.Frame(win);filters.pack(fill="x",pady=5)
        ttk.Label(filters,text="File type:").pack(side="left")
        combo=ttk.Combobox(filters,textvariable=media_filter,values=("All files","All media","Photos only","Videos only","PDF","Word","Excel","PowerPoint","Documents","Audio","Archives","Custom extensions"),state="readonly");combo.pack(side="left");combo.bind("<<ComboboxSelected>>",lambda e:preview())
        ttk.Checkbutton(filters,text="Include subfolders",variable=recursive).pack(side="left",padx=10)
        ttk.Label(filters,text="Custom (e.g. heic,pdf):").pack(side="left")
        ttk.Entry(filters,textvariable=custom,width=22).pack(side="left")
        opts=ttk.Frame(win);opts.pack(fill="x")
        for label,var in (("Prefix",prefix),("Start number",start),("Digits",digits),("Single file name (optional)",single)):
            ttk.Label(opts,text=label).pack(side="left");ttk.Entry(opts,textvariable=var,width=14).pack(side="left")
        tree.pack(fill="both",expand=True,padx=8,pady=8)
        def apply():
            try:
                pairs=[(p,q) for p,q in plan() if p!=q]
                if not pairs:return
                targets=set()
                for p,q in pairs:
                    key=os.path.normcase(str(q))
                    if key in targets or q.exists():raise ValueError("Name already exists: "+str(q))
                    targets.add(key)
                    if p.is_symlink() or any(x.is_symlink() for x in p.parents):raise ValueError("Symbolic links are not supported: "+str(p))
                    if not p.is_file():raise ValueError("File unavailable: "+str(p))
                cloud_paths=[]
                for p,q in pairs:
                    cloud=any(part.lower().startswith("onedrive") for part in p.parts)
                    for k in ("OneDrive","OneDriveConsumer","OneDriveCommercial"):
                        base=os.environ.get(k)
                        if base and p.absolute().is_relative_to(Path(base).absolute()):cloud=True
                    if getattr(p.stat(),"st_file_attributes",0)&(0x1000|0x40000|0x400000):cloud=True
                    if cloud:cloud_paths.append(p)
                if cloud_paths and not messagebox.askyesno("OneDrive sync warning",f"{len(cloud_paths)} cloud files will be renamed in the synced folder. These changes may sync to OneDrive and other devices. Continue?",parent=win):return
                if not messagebox.askyesno("Confirm rename",f"Rename {len(pairs)} files? Extensions are preserved.",parent=win):return
                done=[]
                try:
                    for p,q in pairs:
                        if q.exists():raise FileExistsError(str(q))
                        p.rename(q);done.append((p,q))
                        with (HOME/"rename_history.csv").open("a",newline="",encoding="utf-8") as out:csv.writer(out).writerow([str(p),str(q)])
                        with connect() as db:db.execute("UPDATE OR REPLACE media SET path=? WHERE path=?",(str(q),str(p)))
                finally:
                    mapping=dict(done);paths[:]=[mapping.get(p,p) for p in paths]
                    self.report=[];self.show_results([]);preview()
                messagebox.showinfo("Renamed",f"Renamed {len(done)} files. Compare indexed files again to refresh results.",parent=win)
            except Exception as e:messagebox.showerror("Rename stopped",str(e)+"; check rename_history.csv in "+str(HOME),parent=win)
        controls=ttk.Frame(win);controls.pack(pady=8)
        ttk.Button(controls,text="Preview names",command=preview).pack(side="left")
        ttk.Button(controls,text="Apply rename",command=apply).pack(side="left")
    def gallery(self,title):
        tree=self.trees[title]
        ids=list(tree.selection()) or list(tree.get_children())
        if not ids: return
        win=tk.Toplevel(self.root);win.title("Duplicate gallery");win.geometry("1000x680")
        pos=tk.IntVar(value=0)
        body=ttk.Frame(win);body.pack(fill="both",expand=True)
        label=ttk.Label(win);label.pack()
        def render():
            for child in body.winfo_children():child.destroy()
            win.images=[]
            start=pos.get()
            for row,iid in enumerate(ids[start:start+3]):
                f=self.rows.get((title,iid))
                if not f:continue
                for col,r in enumerate(f[1:3]):
                    p=Path(r[0]);panel=ttk.Frame(body,padding=5);panel.grid(row=row,column=col,sticky="nsew")
                    ttk.Label(panel,text=("KEEP candidate: " if col==0 else "Extra candidate: ")+p.name,wraplength=440).pack()
                    try:
                        if getattr(p.stat(),"st_file_attributes",0)&(0x1000|0x40000|0x400000):raise ValueError("Cloud-only preview skipped")
                        if r[3]=="image":
                            with Image.open(p) as src:im=ImageOps.exif_transpose(src).convert("RGB")
                        else:
                            cap=cv2.VideoCapture(str(p))
                            try:ok,frame=cap.read()
                            finally:cap.release()
                            if not ok:raise ValueError("Video preview unavailable")
                            im=Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
                        im.thumbnail((400,140));photo=ImageTk.PhotoImage(im);win.images.append(photo);ttk.Label(panel,image=photo).pack()
                    except Exception as e:ttk.Label(panel,text=str(e)).pack()
            label.configure(text=f"Pairs {start+1}–{min(start+3,len(ids))} of {len(ids)}")
        nav=ttk.Frame(win);nav.pack()
        def step(delta):
            pos.set(max(0,min(((len(ids)-1)//3)*3,pos.get()+delta)));render()
        ttk.Button(nav,text="Previous",command=lambda:step(-3)).pack(side="left")
        ttk.Button(nav,text="Next",command=lambda:step(3)).pack(side="left")
        render()
    def delete_selected(self,title):
        if self.worker and self.worker.is_alive():return
        selected=[self.rows[(title,i)] for i in self.trees[title].selection()]
        selected=[f for f in selected if f[0]=="Exact"]
        if not selected:return
        if not messagebox.askyesno("Confirm Recycle Bin",f"Move up to {len(selected)} exact extra copies to the Windows Recycle Bin? Cloud and protected locations are skipped. One verified copy per group is retained."):return
        def work():
            moved=set()
            for _,a,b,_ in selected:
                if self.stop.is_set():break
                p,keep=Path(b[0]),Path(a[0])
                try:
                    if p.resolve()==keep.resolve():continue
                    for item in (p,keep):
                        if any(part.lower().startswith("onedrive") for part in item.parts) or any(getattr(x.stat(),"st_file_attributes",0)&(0x400|0x1000|0x40000|0x400000) for x in (item,*item.parents)):
                            raise ValueError("Cloud or reparse-point location")
                        for key in ("OneDrive","OneDriveConsumer","OneDriveCommercial"):
                            base=os.environ.get(key)
                            if base and item.resolve().is_relative_to(Path(base).resolve()):raise ValueError("OneDrive location")
                    if digest(p)!=b[4] or digest(keep)!=b[4]:raise ValueError("Files changed; rescan")
                    send2trash(str(p))
                    moved.add(str(p))
                    with connect() as db:db.execute("DELETE FROM media WHERE path=?",(str(p),))
                    self.q.put("Recycled: "+str(p))
                except Exception as e:self.q.put("Not moved: "+str(p)+" | "+str(e))
            self.q.put(("results",[f for f in self.findings if not moved.intersection((f[1][0],f[2][0]))]))
            self.q.put(f"Moved {len(moved)} files to Recycle Bin. Restore using Windows Recycle Bin.")
        self.launch(work)
    def refresh_stats(self):
        with connect() as db:
            count,total=db.execute("SELECT COUNT(*),COALESCE(SUM(size),0) FROM media").fetchone()
        exact=[f for f in self.findings if f[0]=="Exact"]
        extra={f[2][0]:f[2][1] for f in exact}
        for var,value in zip(self.metrics,(f"{count:,}",f"{total/1024**3:.2f} GB",f"{len(extra):,}",f"{sum(extra.values())/1024**3:.2f} GB",f"{sum(f[0]=='Similar' for f in self.findings):,}")):var.set(value)
        self.stats.set(f"Indexed files: {count:,} | Indexed size: {total/1024**3:.2f} GB\nExact duplicate copies: {len(extra):,} | Potential savings: {sum(extra.values())/1024**3:.2f} GB\nSimilar pairs: {sum(f[0]=='Similar' for f in self.findings):,}\nResults are candidates for review, not deletion instructions.")
    def show_results(self,findings):
        self.findings=findings
        self.rows.clear()
        for tree in self.trees.values(): tree.delete(*tree.get_children())
        for f in findings:
            kind,a,b,score=f
            title="Similar Files" if kind=="Similar" else ("Duplicate Photos" if a[3]=="image" else "Duplicate Videos")
            iid=self.trees[title].insert("","end",values=(kind if kind=="Exact" else f"{score:.1f}% hash similarity",a[0],b[0],f"{b[1]/1024**2:.2f} MB"))
            self.rows[(title,iid)]=f
        self.refresh_stats()
        self.tabs.select(self.pages["Dashboard"])
    def preview(self,title):
        sel=self.trees[title].selection()
        if not sel:return
        f=self.rows[(title,sel[0])]
        win=tk.Toplevel(self.root);win.title("Review files | no automatic deletion")
        win.geometry("1000x600")
        win.images=[]
        for col,r in enumerate(f[1:3]):
            p=Path(r[0])
            panel=ttk.Frame(win,padding=12);panel.grid(row=0,column=col,sticky="nsew")
            win.columnconfigure(col,weight=1)
            ttk.Label(panel,text=f"File {'AB'[col]}: {p.name}",wraplength=450).pack()
            ttk.Label(panel,text=str(p),wraplength=450).pack()
            ttk.Label(panel,text=f"{r[1]/1024**2:.2f} MB | {datetime.datetime.fromtimestamp(r[2]/1e9)}").pack()
            try:
                st=p.stat()
                if getattr(st,"st_file_attributes",0)&(0x1000|0x40000|0x400000):
                    raise ValueError("Cloud-only: preview skipped to avoid downloading")
                if r[3]=="image":
                    with Image.open(p) as src: im=ImageOps.exif_transpose(src).convert("RGB")
                else:
                    cap=cv2.VideoCapture(str(p))
                    try: ok,frame=cap.read()
                    finally: cap.release()
                    if not ok: raise ValueError("Video preview unavailable")
                    im=Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
                ttk.Label(panel,text=f"Resolution: {im.width} x {im.height}").pack()
                im.thumbnail((440,330));photo=ImageTk.PhotoImage(im);win.images.append(photo)
                ttk.Label(panel,image=photo).pack()
            except Exception as e: ttk.Label(panel,text=str(e),wraplength=440).pack()
            ttk.Button(panel,text="Open folder",command=lambda p=p:os.startfile(str(p.parent))).pack(pady=4)
            ttk.Button(panel,text="Quarantine this file",command=lambda r=r,other=f[2 if col==0 else 1],w=win:self.quarantine(r,other,w)).pack(pady=4)
        ttk.Label(win,text="Visual similarity is not proof of duplication. Review both files.",wraplength=900).grid(row=1,column=0,columnspan=2)
    def quarantine(self,r,other,win):
        if self.worker and self.worker.is_alive(): return
        p=Path(r[0]);keep=Path(other[0])
        # Only local exact duplicates; block known OneDrive paths and reparse points.
        if r[4]!=other[4]:
            messagebox.showwarning("Review only","Similar files cannot be moved automatically.");return
        for item in (p,keep):
            if any(part.lower().startswith("onedrive") for part in item.parts) or any(getattr(x.stat(),"st_file_attributes",0)&(0x400|0x1000|0x40000|0x400000) for x in (item,*item.parents)):
                messagebox.showwarning("Protected location","Cloud or reparse-point files are review only.");return
        if not messagebox.askyesno("Confirm quarantine",f"Move this exact duplicate?\\n{p}\\nKeep: {keep}"):return
        try:
            if p.resolve()==keep.resolve() or digest(p)!=r[4] or digest(keep)!=r[4]:raise ValueError("Files changed; rescan.")
            dest=p.parent/".SmartMediaQuarantine";dest.mkdir(exist_ok=True)
            target=dest/(str(__import__("uuid").uuid4())+"_"+p.name)
            with (HOME/"quarantine.csv").open("a",newline="",encoding="utf-8") as out:
                csv.writer(out).writerow([str(p),str(target)])
            p.rename(target)
            with connect() as db:db.execute("DELETE FROM media WHERE path=?",(str(p),))
            win.destroy();self.show_results([f for f in self.findings if str(p) not in (f[1][0],f[2][0])])
            messagebox.showinfo("Moved",f"Recover manually from: {target}")
        except Exception as e:messagebox.showerror("Not moved",str(e))
    def export_csv(self):
        p=filedialog.asksaveasfilename(defaultextension=".csv")
        if p:
            with open(p,"w",newline="",encoding="utf-8-sig") as out:
                writer=csv.writer(out);writer.writerow(["Type","Hash similarity","File A","File B","Bytes A","Bytes B"])
                for kind,a,b,score in self.findings:writer.writerow([kind,score,a[0],b[0],a[1],b[1]])
    def export(self):
        p=filedialog.asksaveasfilename(defaultextension=".txt")
        if p: Path(p).write_text("\n\n".join(self.report),encoding="utf-8")
if __name__=="__main__":
    App().root.mainloop()
