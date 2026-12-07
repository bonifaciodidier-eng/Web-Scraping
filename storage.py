import csv
import os
import uuid
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import quote_plus
from dotenv import load_dotenv
from sqlalchemy import Column,Integer,MetaData,String,Table,Text,UniqueConstraint,create_engine,insert,inspect,select,func

load_dotenv(Path(__file__).with_name(".env"));connection_string=os.getenv("AZURE_SQL_CONNECTIONSTRING","").strip();database_url=os.getenv("DATABASE_URL","").strip()
if connection_string:engine=create_engine("mssql+pyodbc:///?odbc_connect="+quote_plus(connection_string),pool_pre_ping=True)
elif database_url:engine=create_engine(database_url,pool_pre_ping=True)
else:
    db_path=Path(__file__).with_name("comentarios.db");engine=create_engine(f"sqlite:///{db_path.as_posix()}",connect_args={"check_same_thread":False})
metadata=MetaData()
comments=Table("social_comments",metadata,Column("id",Integer,primary_key=True,autoincrement=True),Column("platform",String(30),nullable=False),Column("external_id",String(255),nullable=False),Column("content_title",Text,nullable=False,default=""),Column("content_url",Text,nullable=False,default=""),Column("author",Text,nullable=False,default=""),Column("comment",Text,nullable=False),Column("published_at",String(80),nullable=False,default=""),Column("sentiment",String(20),nullable=False,default="neutral"),Column("collected_at",String(40),nullable=False),UniqueConstraint("platform","external_id",name="uq_social_comment_source_id"))

def init_storage():
    metadata.create_all(engine);_migrate_legacy_sqlite()

def _migrate_legacy_sqlite():
    if engine.dialect.name!="sqlite":return
    inspector=inspect(engine)
    if "comments" not in inspector.get_table_names():return
    columns={col["name"] for col in inspector.get_columns("comments")}
    if not {"source","content_title","author","comment","published_at","sentiment"}.issubset(columns):return
    with engine.begin() as conn:
        for row in conn.exec_driver_sql("SELECT id,source,content_title,author,comment,published_at,sentiment FROM comments").mappings():
            legacy_id=f"legacy-{row['id']}";exists=conn.execute(select(comments.c.id).where(comments.c.platform==row["source"],comments.c.external_id==legacy_id)).first()
            if not exists and row["comment"]:conn.execute(insert(comments).values(platform=row["source"],external_id=legacy_id,content_title=row["content_title"] or "",content_url="",author=row["author"] or "",comment=row["comment"],published_at=row["published_at"] or "",sentiment=row["sentiment"] or "neutral",collected_at=datetime.now(timezone.utc).isoformat()))

def insert_comments(platform,title,content_url,rows,classify):
    collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds");saved=0
    with engine.begin() as conn:
        for row in rows:
            comment=(row.get("comment") or "").strip()
            if not comment:continue
            external_id=str(row.get("id") or uuid.uuid4());exists=conn.execute(select(comments.c.id).where(comments.c.platform==platform,comments.c.external_id==external_id)).first()
            if exists:continue
            conn.execute(insert(comments).values(platform=platform,external_id=external_id,content_title=row.get("title") or title or "",content_url=row.get("url") or content_url or "",author=row.get("author") or "",comment=comment,published_at=row.get("date") or "",sentiment=classify(comment),collected_at=collected_at));saved+=1
    return saved

def recent_comments(limit=1000):
    with engine.connect() as conn:rows=conn.execute(select(comments).order_by(comments.c.id.desc()).limit(limit)).mappings().all()
    return [dict(row) for row in rows]
def sentiment_counts():
    with engine.connect() as conn:rows=conn.execute(select(comments.c.sentiment,func.count()).group_by(comments.c.sentiment)).all()
    return {sentiment:count for sentiment,count in rows}
def export_comments(path):
    rows=recent_comments(100000);fields=["platform","content_title","content_url","author","comment","published_at","sentiment","collected_at"]
    with open(path,"w",encoding="utf-8-sig",newline="") as file:
        writer=csv.DictWriter(file,fieldnames=fields);writer.writeheader()
        for row in rows:writer.writerow({key:row.get(key,"") for key in fields})
    return len(rows)
