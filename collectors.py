import os
import json
import re
import hashlib
from urllib.parse import parse_qs,urlparse,urlunparse
from urllib.robotparser import RobotFileParser
import requests
from bs4 import BeautifulSoup

def request_json(url,params=None,headers=None):
    response=requests.get(url,params=params,headers=headers,timeout=25)
    try:payload=response.json()
    except ValueError:payload={}
    if not response.ok:
        error=payload.get("error",{});message=error.get("message") if isinstance(error,dict) else str(error)
        detail=message or payload.get("detail")
        if not detail:detail=f"HTTP {response.status_code}"
        raise RuntimeError(f"La plataforma rechazó la solicitud: {detail}")
    return payload

def youtube_video_id(value):
    parsed=urlparse(value)
    if parsed.hostname in ("youtu.be","www.youtu.be"):return parsed.path.strip("/").split("/")[0]
    if parsed.hostname and "youtube.com" in parsed.hostname:
        if parsed.path=="/watch":return parse_qs(parsed.query).get("v",[None])[0]
        if parsed.path.startswith(("/shorts/","/embed/")):return parsed.path.split("/")[2]
    return value.strip() if re.fullmatch(r"[\w-]{11}",value.strip()) else None

def collect_youtube(url_or_id,limit):
    key=os.getenv("YOUTUBE_API_KEY","").strip();video_id=youtube_video_id(url_or_id)
    if not key:raise ValueError("Configura YOUTUBE_API_KEY en .env para usar YouTube Data API.")
    if not video_id:raise ValueError("Pega un enlace de video de YouTube o su ID.")
    base="https://www.googleapis.com/youtube/v3/";meta=request_json(base+"videos",{"part":"snippet","id":video_id,"key":key})
    if not meta.get("items"):raise ValueError("No encontré ese video o no está disponible.")
    title=meta["items"][0]["snippet"].get("title","Video de YouTube");video_url=f"https://www.youtube.com/watch?v={video_id}";rows=[];token=None
    while len(rows)<limit:
        params={"part":"snippet","videoId":video_id,"maxResults":min(100,limit-len(rows)),"textFormat":"plainText","key":key}
        if token:params["pageToken"]=token
        page=request_json(base+"commentThreads",params)
        for item in page.get("items",[]):
            comment=item["snippet"]["topLevelComment"];data=comment["snippet"]
            rows.append({"id":comment.get("id"),"comment":data.get("textDisplay",""),"author":data.get("authorDisplayName",""),"date":data.get("publishedAt","")})
        token=page.get("nextPageToken")
        if not token or not page.get("items"):break
    return title,video_url,rows

def facebook_post_id(value):
    raw=value.strip()
    if re.fullmatch(r"\d+_\d+",raw) or raw.isdigit():return raw
    path=urlparse(raw).path;match=re.search(r"(\d+_\d+)",raw) or re.search(r"/posts/(\d+)",path)
    if match:return match.group(1)
    raise ValueError("Usa el ID de una publicación de una Página de Facebook o un enlace que contenga ese ID. No se leen perfiles privados.")

def collect_facebook(value,limit):
    token=os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN","").strip();version=os.getenv("META_GRAPH_VERSION","v27.0").strip();post_id=facebook_post_id(value)
    if not token:raise ValueError("Configura FACEBOOK_PAGE_ACCESS_TOKEN en .env; Meta exige token y permisos de Página.")
    base=f"https://graph.facebook.com/{version}";meta=request_json(f"{base}/{post_id}",{"fields":"id,message,permalink_url,from,created_time","access_token":token})
    title=(meta.get("message") or f"Publicación de {(meta.get('from') or {}).get('name','Facebook')}").replace("\n"," ")[:180];post_url=meta.get("permalink_url",value);rows=[];cursor=None
    while len(rows)<limit:
        params={"fields":"id,message,created_time,from{name,id}","limit":min(100,limit-len(rows)),"access_token":token}
        if cursor:params["after"]=cursor
        page=request_json(f"{base}/{post_id}/comments",params)
        for item in page.get("data",[]):
            author=item.get("from") or {};rows.append({"id":item.get("id"),"comment":item.get("message",""),"author":author.get("name","Cuenta no disponible"),"date":item.get("created_time","")})
        cursor=(page.get("paging",{}).get("cursors") or {}).get("after")
        if not cursor or not page.get("data"):break
    return title,post_url,rows

def x_post_id(value):
    match=re.search(r"/status/(\d+)",value)
    if match:return match.group(1)
    if value.strip().isdigit():return value.strip()
    raise ValueError("Pega un enlace de X con /status/ID o el ID de la publicación.")

def collect_x(value,limit):
    token=os.getenv("X_BEARER_TOKEN","").strip();post_id=x_post_id(value)
    if not token:raise ValueError("Configura X_BEARER_TOKEN en .env. X requiere una app con acceso habilitado.")
    headers={"Authorization":f"Bearer {token}"};root=request_json(f"https://api.x.com/2/tweets/{post_id}",{"tweet.fields":"author_id,created_at,conversation_id","expansions":"author_id","user.fields":"name,username"},headers)
    post=root.get("data")
    if not post:raise ValueError("No encontré esa publicación de X o el token no puede verla.")
    title=post.get("text","Publicación de X").replace("\n"," ")[:180];post_url=f"https://x.com/i/status/{post_id}";query=f"conversation_id:{post.get('conversation_id',post_id)} -is:retweet";rows=[];next_token=None
    while len(rows)<limit:
        params={"query":query,"max_results":min(100,max(10,limit-len(rows))),"tweet.fields":"author_id,created_at,conversation_id","expansions":"author_id","user.fields":"name,username"}
        if next_token:params["next_token"]=next_token
        page=request_json("https://api.x.com/2/tweets/search/recent",params,headers);users={u["id"]:u for u in page.get("includes",{}).get("users",[])}
        for item in page.get("data",[]):
            author=users.get(item.get("author_id"),{});rows.append({"id":item.get("id"),"comment":item.get("text",""),"author":author.get("username") or author.get("name","Cuenta no disponible"),"date":item.get("created_at","")})
        next_token=page.get("meta",{}).get("next_token")
        if not next_token or not page.get("data"):break
    return title,post_url,rows[:limit]

def collect_public_web(value,limit):
    parsed=urlparse(value)
    if parsed.scheme not in ("http","https") or not parsed.netloc:
        raise ValueError("Pega una dirección web completa que empiece con https:// o http://.")
    host=(parsed.hostname or "").lower()
    if any(host==domain or host.endswith("."+domain) for domain in ("youtube.com","youtu.be","facebook.com","x.com","twitter.com")):
        raise ValueError("Para redes sociales usa su API desde el selector de fuente. Este modo es solo para páginas web públicas.")
    robots_url=urlunparse((parsed.scheme,parsed.netloc,"/robots.txt","","",""))
    try:
        robots_response=requests.get(robots_url,headers={"User-Agent":"AcademicCommentAnalyzer/1.0"},timeout=15)
        if robots_response.status_code==200:
            rules=RobotFileParser();rules.set_url(robots_url);rules.parse(robots_response.text.splitlines())
            if not rules.can_fetch("AcademicCommentAnalyzer",value):
                raise ValueError("El sitio bloquea esta página en robots.txt; el scraper no la descargará.")
        elif robots_response.status_code not in (404,410):
            raise ValueError(f"No pude comprobar robots.txt del sitio (HTTP {robots_response.status_code}).")
    except requests.RequestException as exc:
        raise ValueError(f"No pude consultar robots.txt: {exc}") from exc
    response=requests.get(value,headers={"User-Agent":"AcademicCommentAnalyzer/1.0"},timeout=20)
    if not response.ok:raise ValueError(f"El sitio devolvió HTTP {response.status_code}.")
    soup=BeautifulSoup(response.text,"html.parser")
    title=(soup.title.get_text(" ",strip=True) if soup.title else host)[:180]
    rows=[];seen=set()
    def add(text,author="",date="",identifier=""):
        text=(text or "").strip()
        if not text:return
        digest=identifier or hashlib.sha256((value+"|"+text).encode("utf-8")).hexdigest()
        if digest in seen:return
        seen.add(digest);rows.append({"id":digest,"comment":text,"author":author or "","date":date or ""})
    for script in soup.select('script[type="application/ld+json"]'):
        try:data=json.loads(script.string or script.get_text())
        except (json.JSONDecodeError,TypeError):continue
        stack=data if isinstance(data,list) else [data]
        while stack:
            item=stack.pop()
            if isinstance(item,list):stack.extend(item);continue
            if not isinstance(item,dict):continue
            typ=item.get("@type",[]);typ=[typ] if isinstance(typ,str) else typ
            if "Comment" in typ:
                author=item.get("author",{});author=author.get("name","") if isinstance(author,dict) else str(author)
                add(item.get("text") or item.get("commentText"),author,item.get("datePublished",""),str(item.get("@id") or item.get("identifier") or ""))
            stack.extend(v for v in item.values() if isinstance(v,(dict,list)))
    if not rows:
        for node in soup.select('[itemprop="comment"], .comment, article.comment, li.comment'):
            text_node=node.select_one('[itemprop="text"], .comment-text, .comment-content')
            body=text_node.get_text(" ",strip=True) if text_node else node.get_text(" ",strip=True)
            author_node=node.select_one('[itemprop="author"], .author, .username, .comment-author')
            date_node=node.select_one("time[datetime], time, [itemprop='datePublished']")
            add(body,author_node.get_text(" ",strip=True) if author_node else "",
                (date_node.get("datetime") or date_node.get_text(" ",strip=True)) if date_node else "",
                node.get("id", ""))
            if len(rows)>=limit:break
    if not rows:
        raise ValueError("No encontré comentarios en el HTML público. La página podría cargarlos con JavaScript o usar otra estructura; utiliza una API o importa un CSV.")
    return title,value,rows[:limit]
