import csv
import re
import threading
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from dotenv import load_dotenv
load_dotenv(Path(__file__).with_name(".env"))
from collectors import collect_facebook, collect_public_web, collect_x, collect_youtube
from storage import export_comments, init_storage, insert_comments, recent_comments, sentiment_counts

STOP=set("de la que el en y a los las un una por para con es del se su lo me mi fue muy como".split())
POSITIVE=set("bueno genial excelente interesante divertido gracias útil bonito increíble encanta amo feliz recomendable perfecto mejor".split())
NEGATIVE=set("malo horrible aburrido pésimo terrible decepción inútil odio triste falso caro lento problema".split())

def sentiment(text):
    words=re.findall(r"[a-záéíóúñ]+",text.lower()); score=sum(w in POSITIVE for w in words)-sum(w in NEGATIVE for w in words)
    return "positivo" if score>0 else "negativo" if score<0 else "neutral"

class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title("Analizador de comentarios"); self.geometry("1120x720"); self.minsize(850,560); init_storage()
        self.source=tk.StringVar(value="YouTube"); self.target=tk.StringVar(); self.limit=tk.IntVar(value=300); self.status=tk.StringVar(value="Elige una plataforma y pega el enlace o identificador.")
        ttk.Label(self,text="Sistema de análisis de comentarios",font=("Segoe UI",18,"bold")).pack(pady=(12,8))
        bar=ttk.Frame(self); bar.pack(fill="x",padx=14)
        ttk.Label(bar,text="Fuente:").pack(side="left")
        ttk.Combobox(bar,textvariable=self.source,state="readonly",width=15,values=("YouTube","Facebook","X","Web pública")).pack(side="left",padx=(5,12))
        ttk.Label(bar,text="URL o ID:").pack(side="left"); ttk.Entry(bar,textvariable=self.target).pack(side="left",fill="x",expand=True,padx=5)
        ttk.Label(bar,text="Máx. comentarios:").pack(side="left"); ttk.Spinbox(bar,from_=1,to=2000,textvariable=self.limit,width=6).pack(side="left",padx=5)
        actions=ttk.Frame(self); actions.pack(fill="x",padx=14,pady=8)
        for label,command in (("Recolectar y guardar",self.collect),("Importar CSV",self.import_csv),("Actualizar historial",self.refresh),("Exportar CSV",self.export_csv),("Gráfico",self.chart)):
            ttk.Button(actions,text=label,command=command).pack(side="left",padx=(0,6))
        self.summary=ttk.Label(self,text="",font=("Segoe UI",11)); self.summary.pack(pady=(4,2))
        self.keywords=ttk.Label(self,text="",wraplength=1080,justify="left"); self.keywords.pack(fill="x",padx=16,pady=(2,6))
        columns=("platform","title","author","date","sentiment","comment"); self.table=ttk.Treeview(self,columns=columns,show="headings",height=20)
        labels={"platform":"Fuente","title":"Contenido","author":"Autor","date":"Fecha","sentiment":"Sentimiento","comment":"Comentario"}; widths={"platform":90,"title":190,"author":130,"date":145,"sentiment":100,"comment":440}
        for col in columns: self.table.heading(col,text=labels[col]); self.table.column(col,width=widths[col],minwidth=65,stretch=col=="comment")
        self.table.pack(fill="both",expand=True,padx=14,pady=6); ttk.Label(self,textvariable=self.status,anchor="w").pack(fill="x",padx=14,pady=6); self.refresh()

    def collect(self):
        source,target=self.source.get(),self.target.get().strip()
        if not target: messagebox.showinfo("Falta el enlace","Pega la URL o el identificador de la publicación."); return
        try: limit=max(1,min(int(self.limit.get()),2000))
        except (ValueError,tk.TclError): messagebox.showerror("Límite inválido","Escribe un número entre 1 y 2000."); return
        self.status.set(f"Conectando con {source}…"); threading.Thread(target=self._collect_worker,args=(source,target,limit),daemon=True).start()

    def _collect_worker(self,source,target,limit):
        try:
            title,url,rows={"YouTube":collect_youtube,"Facebook":collect_facebook,"X":collect_x,"Web pública":collect_public_web}[source](target,limit)
            inserted=insert_comments(source,title,url,rows,sentiment)
            self.after(0,lambda:self._collection_done(source,title,inserted,len(rows)))
        except Exception as exc: self.after(0,lambda error=str(exc):self._collection_error(error))

    def _collection_done(self,source,title,inserted,total):
        self.status.set(f"{source}: {inserted} comentarios nuevos guardados de {total} recibidos. Contenido: {title}"); self.refresh()
    def _collection_error(self,error): self.status.set("No se pudo completar la recolección."); messagebox.showerror("Error de recolección",error)

    def import_csv(self):
        path=filedialog.askopenfilename(filetypes=[("Archivos CSV","*.csv")])
        if not path:return
        try:
            with open(path,encoding="utf-8-sig",newline="") as file:
                reader=csv.DictReader(file)
                if not reader.fieldnames or "comment" not in reader.fieldnames: raise ValueError("El CSV debe tener una columna llamada comment.")
                rows=[{"id":item.get("comment_id") or None,"comment":item.get("comment","" ).strip(),"author":item.get("author",""),"date":item.get("date",""),"title":item.get("title",""),"url":item.get("url","")} for item in reader]
            inserted=insert_comments("CSV","Importación CSV","",rows,sentiment); self.status.set(f"Importados {inserted} comentarios nuevos desde CSV."); self.refresh()
        except Exception as exc: messagebox.showerror("Error al importar CSV",str(exc))

    def refresh(self):
        rows=recent_comments(1000)
        for item in self.table.get_children():self.table.delete(item)
        counts,words=Counter(),Counter()
        for row in rows:
            counts[row["sentiment"]]+=1; words.update(w for w in re.findall(r"[a-záéíóúñ]+",row["comment"].lower()) if len(w)>2 and w not in STOP)
            self.table.insert("","end",values=(row["platform"],row["content_title"][:70],row["author"][:45],row["published_at"][:25],row["sentiment"],row["comment"][:180]))
        total=sum(counts.values()); self.summary.config(text=f"En pantalla: {total} | Positivos: {counts['positivo']} | Negativos: {counts['negativo']} | Neutrales: {counts['neutral']}")
        self.keywords.config(text="Palabras frecuentes: "+(", ".join(f"{w} ({n})" for w,n in words.most_common(15)) or "sin datos"))

    def export_csv(self):
        path=filedialog.asksaveasfilename(defaultextension=".csv",filetypes=[("CSV","*.csv")],initialfile="comentarios_exportados.csv")
        if not path:return
        try:self.status.set(f"Exportados {export_comments(path)} comentarios a CSV.")
        except Exception as exc:messagebox.showerror("Error al exportar",str(exc))

    def chart(self):
        try:import matplotlib.pyplot as plt
        except ImportError:messagebox.showerror("Falta dependencia","Ejecuta: python -m pip install matplotlib");return
        counts=sentiment_counts(); labels=["positivo","negativo","neutral"]; values=[counts.get(k,0) for k in labels]
        if not sum(values):messagebox.showinfo("Sin datos","Primero importa comentarios.");return
        plt.figure(figsize=(6,4));plt.bar(labels,values,color=["#38a169","#e05252","#718096"]);plt.title("Distribución de sentimientos");plt.ylabel("Comentarios");plt.tight_layout();plt.show()

if __name__=="__main__":App().mainloop()
