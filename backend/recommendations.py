"""Progressive discovery with transparent local ranking, not the platform feed algorithm."""
from __future__ import annotations
import asyncio,re,time
import hashlib
from collections import Counter
from datetime import datetime
from .core import LoginRequired,now,redact

KEYWORD='美女单人热舞'
KEYWORDS=(KEYWORD,'甜美 单人舞蹈','御姐 单人舞蹈')
DAYS=7
TTL=300
MIN_LIKES=1000
SORTS={'balanced','latest','likes'}

def number(value,default=0):
    try:
        n=float(value)
        return n if n==n and abs(n)!=float('inf') else default
    except (TypeError,ValueError):return default

def rank_candidates(rows,at=None,sort='balanced',limit=18):
    if sort not in SORTS:raise ValueError('不支持的推荐排序')
    at=time.time() if at is None else at;cutoff=at-DAYS*86400;found={}
    for original in rows:
        row=dict(original);title=str(row.get('title') or '');published=number(row.get('published'))
        likes=number((row.get('stats') or {}).get('digg_count'))
        if not row.get('id') or row.get('images') or not published:continue
        if row.get('author_gender') in {1,'1'} or likes<MIN_LIKES:continue
        if not cutoff<=published<=at+300:continue
        if not re.search(r'舞|dance|choreography',title,re.I):continue
        if re.search(r'双人|多人|群舞|齐舞|舞团|各跳各的|三人|四人|两人|二人|男团|男生|男孩|小朋友|幼儿|儿童|宝宝',title):continue
        if re.search(r'教程|教学|虚拟|动画|3d|ai舞|模板|面具|遮脸|挡脸',title,re.I):continue
        row['published']=published
        found[str(row['id'])]=row
    candidates=list(found.values())
    metrics={
        'likes':lambda r:(number((r.get('stats') or {}).get('digg_count')),r['published'],str(r['id'])),
        'latest':lambda r:(r['published'],number((r.get('stats') or {}).get('digg_count')),str(r['id'])),
        # This is a snapshot proxy, never a measured growth rate or views/follower score.
        'momentum':lambda r:(number((r.get('stats') or {}).get('digg_count'))/(max(0,(at-r['published'])/3600)+6)**.5,r['published'],str(r['id']))}
    positions={key:{str(r['id']):i+1 for i,r in enumerate(sorted(candidates,key=metric,reverse=True))} for key,metric in metrics.items()}
    for row in candidates:
        rid=str(row['id']);score=sum(1/(60+positions[k][rid]) for k in metrics)
        row['recommendation']={'score':round(score,6),'sort':sort,'signals':['近7天','千赞以上','标题匹配舞蹈'],'visual_status':'unverified','method':'点赞、新鲜度及时间归一化点赞的排名融合；非实测涨速'}
    ordered=sorted(candidates,key=(lambda r:(r['recommendation']['score'],metrics['likes'](r))) if sort=='balanced' else metrics[sort],reverse=True)
    # Hard per-author cap; unknown authors remain separate, never grouped under an empty ID.
    counts={};result=[]
    for row in ordered:
        author=row.get('author_id') or row.get('author') or 'unknown:'+str(row['id'])
        if counts.get(author,0)>=2:continue
        counts[author]=counts.get(author,0)+1;result.append(row)
        if len(result)>=limit:break
    return result

def simhash(value: str) -> int | None:
    text = "".join(re.findall(r"[^\W_]", value.casefold(), re.UNICODE))
    if len(text) < 12:
        return None
    grams = Counter(text[i:i + 3] for i in range(len(text) - 2))
    weights = [0] * 64
    for gram, count in grams.items():
        fingerprint = int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big")
        for bit in range(64):
            weights[bit] += count if fingerprint & (1 << bit) else -count
    return sum(1 << bit for bit, weight in enumerate(weights) if weight > 0)


def rank_quality_posts(posts, config, *, at, theme, persona=None, feedback=None):
    from .viral_ranker import score_traffic

    requested = [t.casefold() for t in re.split(r"[,，、/\s]+", theme) if t]
    style = list(persona.style_tags) if persona else []
    audience = list(persona.audience_tags) if persona else []
    if persona and not style:
        profile = f"{persona.age_style} {persona.hook_style} {' '.join(persona.catchphrases)}".casefold()
        style = [tag for tag in ("通勤", "学院", "甜美", "可爱", "运动", "设计师", "复古",
                                 "日常", "街头", "极简", "cosplay", "lookbook") if tag in profile]
    groups = [tuple(tag.casefold() for tag in group) for group in (style, audience) if group]
    blocked_words = [word.casefold() for word in persona.banned_words] if persona else []
    eligible = []
    rejected = Counter()
    for post in posts:
        blob = f"{post.title} {post.caption_full} {' '.join(post.hashtags)}".casefold()
        match = sum(sum(tag in blob for tag in group) / len(group) for group in groups) / len(groups) if groups else 0
        score = score_traffic(post, config, at=at, match=round(match, 3),
                              feedback=feedback(post) if feedback else 0)
        if requested and not any(term in blob for term in requested):
            reason = "theme_mismatch"
        elif any(word in blob for word in blocked_words) or (groups and not match):
            reason = "persona_mismatch"
        else:
            reason = score["rejection"]
        if reason:
            rejected[reason] += 1
        else:
            eligible.append(post)

    counts = Counter()
    fingerprints = []
    selected = []
    for post in sorted(eligible, key=lambda p: (-p.viral_score, p.platform, p.post_id)):
        author = post.author_id or post.author.casefold() or "__unknown__"
        key = (post.platform, author)
        if counts[key] >= config.max_per_author:
            rejected["author_quota"] += 1
            continue
        title = re.sub(r"\W+", "", post.title.casefold())
        title_hash = simhash(title)
        body_hash = simhash(post.caption_full)
        same_content = any(
            (title and title == old_title)
            or (title_hash is not None and old_head is not None
                and (title_hash ^ old_head).bit_count() <= config.simhash_distance)
            or (body_hash is not None and old_body is not None
                and (body_hash ^ old_body).bit_count() <= config.simhash_distance)
            for old_title, old_head, old_body in fingerprints
        )
        if same_content:
            rejected["similar_content"] += 1
            continue
        counts[key] += 1
        fingerprints.append((title, title_hash, body_hash))
        selected.append(post)
    return selected, dict(rejected)


class Recommendations:
    def __init__(self,db,platform):self.db=db;self.platform=platform;self.tasks={};self.errors={}
    def key(self,account):return 'dance_recommendations_v3:'+account
    def state(self,account='default',sort='balanced'):
        if sort not in SORTS:raise ValueError('不支持的推荐排序')
        if not self.db.query('SELECT id FROM accounts WHERE id=?',(account,)):raise ValueError('账号不存在')
        cached=self.db.get(self.key(account),self.db.get('dance_recommendations_v2:'+account,{}));updated=cached.get('updated')
        age=time.time()-datetime.fromisoformat(updated).timestamp() if updated else None
        running=account in self.tasks and not self.tasks[account].done();error=self.errors.get(account)
        items=rank_candidates(cached.get('pool',cached.get('items',[])),sort=sort) if age is not None and age<1800 else []
        return {'account':account,'keyword':KEYWORD,'keywords':list(KEYWORDS),'sort':sort,'days':DAYS,'min_likes':MIN_LIKES,'items':items,'updated':updated,'stale':age is None or age>TTL,'status':'refreshing' if running else error['status'] if error else 'ready' if updated else 'idle','message':error['message'] if error else cached.get('message',''),'queries_done':cached.get('queries_done',0),'queries_total':len(KEYWORDS),'candidate_count':len(cached.get('pool',cached.get('items',[]))),'matching':'标题与账号信息初筛；未视觉确认女性、单人和不挡脸。综合排序使用公开点赞与发布时间，每位作者最多2条；缺失播放和粉丝数不编造爆款分。'}
    def start(self,account='default',refresh=False,sort='balanced'):
        state=self.state(account,sort)
        if state['status']!='refreshing' and (refresh or state['stale'] or state['status'] in {'error','waiting_login'}):
            self.errors.pop(account,None);self.tasks[account]=asyncio.create_task(self.refresh(account))
        return self.state(account,sort)
    async def refresh(self,account):
        pool={};done=0
        try:
            for keyword in KEYWORDS:
                try:
                    async with asyncio.timeout(25):rows=await self.platform.recommendation_search(keyword,account)
                except LoginRequired:raise
                except Exception as error:
                    if not pool:raise
                    self.errors[account]={'status':'error','message':'部分搜索未完成，已保留本批候选：'+redact(error)}
                    break
                for row in rows:
                    if row.get('id'):pool[str(row['id'])]=row
                done+=1
                if hasattr(self.platform,'search_cache'):self.platform.search_cache.remember(account,rows)
                self.db.set(self.key(account),{'pool':list(pool.values()),'updated':now(),'queries_done':done,'message':'' if rank_candidates(pool.values()) else '本次未取得近7天、千赞以上的匹配视频；未用旧视频填充。'})
        except asyncio.CancelledError:raise
        except Exception as error:
            self.errors[account]={'status':'waiting_login' if isinstance(error,LoginRequired) else 'error','message':'单路搜索超过25秒，请稍后重试；已有结果保留。' if isinstance(error,TimeoutError) else redact(error)}
    async def close(self):
        tasks=list(self.tasks.values())
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
