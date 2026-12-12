"""Original public tool contracts, independent service implementation."""
import json
from pathlib import Path
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import Tool,TextContent
from jsonschema import validate

server=Server('moflow-studio',version='0.1.0')
contracts=json.loads((Path(__file__).parent/'contracts.json').read_text(encoding='utf-8-sig'))
for contract in contracts:
    properties=contract['inputSchema'].get('properties',{})
    if 'confirm' in properties:properties['request_id']={'type':'string','minLength':1,'maxLength':120,'description':'同一次操作的稳定ID；重试时必须复用，另一次操作使用新ID'}
contracts.extend([
 {'name':'moflow_create_production','description':'按已启用规则创建自动视频生产任务，不能修改规则或提高限额','inputSchema':{'type':'object','properties':{'request_id':{'type':'string'},'account':{'type':'string'},'count':{'type':'integer','minimum':1},'ds_budget':{'type':'number'},'rh_budget':{'type':'number'},'rh_unit':{'type':'string'},'notes':{'type':'string'}},'required':['request_id'],'additionalProperties':False}},
 {'name':'moflow_production_status','description':'查询自动生产进度和已有结果','inputSchema':{'type':'object','properties':{'id':{'type':'string'}},'additionalProperties':False}},
 {'name':'moflow_create_workflow','description':'创建独立AI工作流计划','inputSchema':{'type':'object','properties':{'plan':{'type':'object'}},'required':['plan']}},
 {'name':'moflow_analyze_asset','description':'对已有素材执行视觉分析','inputSchema':{'type':'object','properties':{'asset_id':{'type':'string'},'requirements':{'type':'string'}},'required':['asset_id']}},
 {'name':'moflow_reverse_image','description':'图片提示词逆向，保存Markdown','inputSchema':{'type':'object','properties':{'asset_id':{'type':'string'},'rewrite':{'type':'boolean'}},'required':['asset_id']}},
 {'name':'moflow_memory_recommend','description':'读取外置记忆库、历史发布与热点，给出下一条最省额度的选题、路由与发帖频率建议','inputSchema':{'type':'object','properties':{'preferred_route':{'type':'string','enum':['dance','daily_i2v','photo_set']},'remaining_points':{'type':'number'}},'additionalProperties':False}},
 {'name':'moflow_catalog_list','description':'查看人物母版、服装库、场景库、舞蹈参考库素材列表','inputSchema':{'type':'object','properties':{'category':{'type':'string','enum':['characters','outfits','scenes','dances']},'tag':{'type':'string'}},'additionalProperties':False}},
 {'name':'moflow_catalog_add','description':'向结构化素材库登记人物、服装、场景或舞蹈素材','inputSchema':{'type':'object','properties':{'file_path':{'type':'string'},'category':{'type':'string','enum':['characters','outfits','scenes','dances']},'tag':{'type':'string'},'title':{'type':'string'},'prompt_hint':{'type':'string'}},'required':['file_path','category','tag'],'additionalProperties':False}},
 {'name':'moflow_qc_video','description':'纯CPU零额度本地视觉审核视频是否单人、首帧正脸、无挡脸且<=20秒','inputSchema':{'type':'object','properties':{'video_path':{'type':'string'},'use_ollama':{'type':'boolean'},'register_on_pass':{'type':'boolean'},'tag':{'type':'string'}},'required':['video_path'],'additionalProperties':False}},
 {'name':'moflow_run_recipe','description':'按三路由公式调用 RunningHub v2 生产任务（dance/daily_i2v/photo_set）并写入记忆库','inputSchema':{'type':'object','properties':{'mode':{'type':'string','enum':['dance','daily_i2v','photo_set']},'character_path':{'type':'string'},'outfit_path':{'type':'string'},'scene_path':{'type':'string'},'scene_prompt':{'type':'string'},'motion_prompt':{'type':'string'},'reference_video':{'type':'string'},'seconds':{'type':'integer','minimum':3,'maximum':20},'bounce':{'type':'number'},'topic':{'type':'string'},'outfit_tag':{'type':'string'},'scene_tag':{'type':'string'},'wait':{'type':'boolean'}},'required':['mode'],'additionalProperties':False}},
 {'name':'moflow_posewear_search','description':'搜索衣姿 PoseWear 12 大图库（服装/场景/姿势/表情/光影/发型等）返回中英文提示词与图片直链','inputSchema':{'type':'object','properties':{'collection':{'type':'string','enum':['costume','anime','scene','light','pose','depth','portrait','expr','hair','dyn','prop','furn']},'keyword':{'type':'string'},'limit':{'type':'integer','minimum':1,'maximum':30}},'additionalProperties':False}},
 {'name':'moflow_posewear_fetch','description':'从 PoseWear 下载指定参考图到墨流素材库并自动登记','inputSchema':{'type':'object','properties':{'collection':{'type':'string'},'item_id':{'type':'string'},'angle':{'type':'integer'},'tag':{'type':'string'}},'required':['collection','item_id'],'additionalProperties':False}},
 {'name':'moflow_outfit_crawl','description':'按提示词爬取国内外女性全身服装图（淘宝/京东/拼多多公开CDN索引+花瓣+9大海外Shopify女装站）并本地CPU全身骨骼审核与自动无头裁切入库','inputSchema':{'type':'object','properties':{'prompt':{'type':'string'},'style':{'type':'string','enum':['cute','sexy','dorm','college','all']},'region':{'type':'string','enum':['domestic','intl','all']},'target':{'type':'integer','minimum':1,'maximum':60},'use_ollama':{'type':'boolean'}},'additionalProperties':False}},
 {'name':'moflow_outfit_qc','description':'对单张本地服装图执行纯CPU全身骨骼检测、风格打标与可选无头裁切','inputSchema':{'type':'object','properties':{'image_path':{'type':'string'},'prompt':{'type':'string'},'use_ollama':{'type':'boolean'},'headless_out':{'type':'string'}},'required':['image_path'],'additionalProperties':False}},
 {'name':'moflow_prompt_sync','description':'从GitHub同步开源写实图片/视频提示词库到本地索引','inputSchema':{'type':'object','properties':{},'additionalProperties':False}},
 {'name':'moflow_prompt_search','description':'按关键词与模型检索本地开源提示词库','inputSchema':{'type':'object','properties':{'query':{'type':'string'},'model':{'type':'string'},'limit':{'type':'integer','minimum':1,'maximum':50}},'additionalProperties':False}},
 {'name':'moflow_prompt_compile','description':'按6维反AI味公式编译Hailuo/Flux/Qwen提示词并自动剔除AI毒词','inputSchema':{'type':'object','properties':{'model':{'type':'string','enum':['hailuo_i2v','hailuo_video_edit','flux_kontext','qwen_image_edit']},'scene':{'type':'string'},'hairstyle':{'type':'string'},'outfit_desc':{'type':'string'},'action_beats':{'type':'string'},'extra_notes':{'type':'string'}},'additionalProperties':False}},
 {'name':'moflow_realism_audit','description':'纯CPU 4层真实度门禁：检测AI生成率、人脸余弦相似度、塑料肤质、帧闪烁与元数据残留','inputSchema':{'type':'object','properties':{'media_path':{'type':'string'},'anchor_path':{'type':'string'},'max_ai_prob':{'type':'number'},'min_face_sim':{'type':'number'},'use_local_onnx':{'type':'boolean'},'use_sightengine':{'type':'boolean'}},'required':['media_path'],'additionalProperties':False}},
 {'name':'moflow_realism_polish','description':'对图片应用轻量纯CPU物理光学颗粒与去元数据润色，提升手机实拍质感','inputSchema':{'type':'object','properties':{'src_path':{'type':'string'},'dst_path':{'type':'string'},'grain_sigma':{'type':'number'},'vignette':{'type':'number'}},'required':['src_path'],'additionalProperties':False}},
 {'name':'moflow_anime_resolve','description':'将中文/日文/英文二次元角色名解析为精确Booru官方角色标签','inputSchema':{'type':'object','properties':{'character':{'type':'string'}},'required':['character'],'additionalProperties':False}},
 {'name':'moflow_anime_crawl','description':'多源高画质二次元特定角色全身图爬虫（Danbooru/Safebooru/Yande.re/Wallhaven/Bing），自动单人全身过滤、高分辨率打分与dHash去重入库','inputSchema':{'type':'object','properties':{'character':{'type':'string'},'target':{'type':'integer','minimum':1,'maximum':60},'full_body':{'type':'boolean'},'rating':{'type':'string','enum':['safe','sensitive','all']},'extra_tags':{'type':'array','items':{'type':'string'}},'min_width':{'type':'integer'},'min_height':{'type':'integer'}},'required':['character'],'additionalProperties':False}},
])

@server.list_tools()
async def tools():return [Tool(name=x['name'],description=x['description'],inputSchema=x['inputSchema']) for x in contracts]

@server.call_tool()
async def call(name,arguments):
    from .app import db,engine
    from .ai import Plan
    from .core import now,uid,Unsupported
    catalog={x['name']:x for x in contracts}
    try:
        if name not in catalog:raise ValueError('未知工具')
        validate(arguments,catalog[name]['inputSchema']);a=arguments;account=db.get('active_account','default');short=name.removeprefix('douyin_')
        if name=='moflow_create_production':
            from .production_config import ProductionRequest
            result=engine.production.create(ProductionRequest.model_validate(a),mcp=True);engine.production.tick()
        elif name=='moflow_production_status':result=engine.production.get(a['id']) if a.get('id') else engine.production.list()
        elif name=='moflow_create_workflow':result={'run_id':await engine.create_run(Plan.model_validate(a['plan']))}
        elif name in {'moflow_analyze_asset','moflow_reverse_image'}:result={'job_id':db.job('analyze' if 'analyze' in name else 'reverse',a)}
        elif name=='moflow_memory_recommend':
            from .memory_store import MemoryStore
            from .asset_catalog import AssetCatalog
            mem=MemoryStore();cat=AssetCatalog()
            plan=mem.recommend_next_plan(remaining_points=a.get('remaining_points'),preferred_route=a.get('preferred_route'))
            plan['persona']=mem.persona();plan['available_counts']={k:len(cat.list_items(k)) for k in ('characters','outfits','scenes','dances')}
            result=plan
        elif name=='moflow_catalog_list':
            from .asset_catalog import AssetCatalog
            result=AssetCatalog().list_items(a.get('category'),a.get('tag'))
        elif name=='moflow_catalog_add':
            from .asset_catalog import AssetCatalog
            result=AssetCatalog().register(a['file_path'],category=a['category'],tag=a['tag'],title=a.get('title',''),prompt_hint=a.get('prompt_hint',''))
        elif name=='moflow_qc_video':
            import asyncio
            from .local_vision_qc import audit_dance_video
            report=await asyncio.to_thread(audit_dance_video,a['video_path'],use_ollama=bool(a.get('use_ollama',False)))
            if report['passed'] and a.get('register_on_pass'):
                from .asset_catalog import AssetCatalog
                report['registered_asset']=AssetCatalog().register(a['video_path'],category='dances',tag=a.get('tag','gesture'),qc_report=report)
            result=report
        elif name=='moflow_run_recipe':
            import asyncio
            from .memory_store import MemoryStore
            from .workflow_runner import WorkflowRunner
            mem=MemoryStore();char=a.get('character_path') or str((Path(__file__).resolve().parent.parent/mem.persona()['anchor_character']).resolve())
            result=await asyncio.to_thread(WorkflowRunner(memory=mem).run_recipe,mode=a['mode'],character_path=char,outfit_path=a.get('outfit_path'),scene_path=a.get('scene_path'),scene_prompt=a.get('scene_prompt',''),motion_prompt=a.get('motion_prompt',''),reference_video=a.get('reference_video'),seconds=a.get('seconds',5),bounce=a.get('bounce',0.35),topic=a.get('topic',''),outfit_tag=a.get('outfit_tag',''),scene_tag=a.get('scene_tag',''),wait=bool(a.get('wait',False)))
        elif name=='moflow_posewear_search':
            import asyncio
            from .posewear_adapter import PoseWearAdapter
            result=await asyncio.to_thread(PoseWearAdapter().search,a.get('collection','costume'),a.get('keyword',''),a.get('limit',10))
        elif name=='moflow_posewear_fetch':
            import asyncio
            from .posewear_adapter import PoseWearAdapter
            result=await asyncio.to_thread(PoseWearAdapter().download_to_catalog,a['collection'],a['item_id'],a.get('angle',0),a.get('tag','sweet'))
        elif name=='moflow_outfit_crawl':
            import asyncio
            from scripts.crawl_outfits import run_outfit_crawl
            result=await asyncio.to_thread(run_outfit_crawl,prompt=a.get('prompt',''),style=a.get('style','all'),region=a.get('region','all'),target=a.get('target',10),use_ollama=bool(a.get('use_ollama',False)))
        elif name=='moflow_outfit_qc':
            import asyncio
            from .outfit_qc import audit_outfit_image,make_headless_crop
            rep=await asyncio.to_thread(audit_outfit_image,a['image_path'],prompt=a.get('prompt',''),use_ollama=bool(a.get('use_ollama',False)))
            if rep['passed'] and a.get('headless_out'):
                rep['headless_saved']=make_headless_crop(a['image_path'],a['headless_out'],rep.get('neck_y_ratio'))
            result=rep
        elif name=='moflow_prompt_sync':
            import asyncio
            from .prompt_library import sync_community_prompts
            result=await asyncio.to_thread(sync_community_prompts)
        elif name=='moflow_prompt_search':
            from .prompt_library import search_prompts
            result={'items':search_prompts(a.get('query',''),a.get('model',''),a.get('limit',10))}
        elif name=='moflow_prompt_compile':
            from .prompt_library import PromptCompiler
            result=PromptCompiler.compile(model=a.get('model','hailuo_i2v'),scene=a.get('scene','park_walk'),hairstyle=a.get('hairstyle','ponytail'),outfit_desc=a.get('outfit_desc') or 'image0中的日常学院风穿搭',action_beats=a.get('action_beats',''),extra_notes=a.get('extra_notes',''))
        elif name=='moflow_realism_audit':
            import asyncio
            from .ai_realism_gate import audit_realism,DEFAULT_ANCHOR
            result=await asyncio.to_thread(audit_realism,a['media_path'],anchor_path=a.get('anchor_path') or DEFAULT_ANCHOR,max_ai_prob=float(a.get('max_ai_prob',0.55)),min_face_sim=float(a.get('min_face_sim',0.45)),use_local_onnx=bool(a.get('use_local_onnx',True)),use_sightengine=bool(a.get('use_sightengine',False)))
        elif name=='moflow_realism_polish':
            import asyncio
            from .realism_post import polish_image_realism
            result=await asyncio.to_thread(polish_image_realism,a['src_path'],a.get('dst_path'),grain_sigma=float(a.get('grain_sigma',2.6)),vignette=float(a.get('vignette',0.06)))
        elif name=='moflow_anime_resolve':
            import asyncio
            from .anime_connectors import resolve_character_tag
            result=await asyncio.to_thread(resolve_character_tag,a['character'])
        elif name=='moflow_anime_crawl':
            import asyncio
            from scripts.crawl_anime import run_anime_crawl
            result=await asyncio.to_thread(run_anime_crawl,character=a['character'],target=int(a.get('target',20)),full_body=bool(a.get('full_body',True)),rating=a.get('rating','safe'),extra_tags=a.get('extra_tags'),min_width=int(a.get('min_width',650)),min_height=int(a.get('min_height',900)))
        elif short=='auth_status':result=await engine.platform.status(account)
        elif short=='account_list':result=db.list('accounts')
        elif short=='parse_video':result=await engine.platform.detail(a['input'],account)
        elif short=='search_videos':result=await engine.platform.search(a['keyword'],account,count=a.get('count',20))
        elif short=='search_users':result=await engine.platform.search(a.get('keyword',''),account,'user')
        elif short in {'get_user','get_current_user','get_comments','get_comment_replies','get_collection_folders','get_collected_mixes','get_collection_folder_videos','get_mix_videos','get_following'}:
            kind={'get_user':'profile','get_current_user':'current_user','get_comments':'comments','get_comment_replies':'replies','get_collection_folders':'folders','get_collected_mixes':'folders','get_collection_folder_videos':'folder_videos','get_mix_videos':'mix','get_following':'following'}[short]
            result=await engine.platform.read_f2(kind,account,sec_user_id=a.get('sec_uid',''),user_id=a.get('user_id',''),aweme_id=a.get('aweme_id'),item_id=a.get('aweme_id'),comment_id=a.get('comment_id'),collects_id=a.get('collects_id'),mix_id=a.get('series_id'),count=a.get('count',20),cursor=a.get('cursor',0),offset=a.get('offset',0))
        elif short in {'get_feed','get_liked','get_collected','get_user_videos'}:
            kind={'get_feed':'feed','get_liked':'liked','get_collected':'collected','get_following':'following','get_user_videos':'user','get_user':'user'}[short];result=await engine.platform.listing(kind,account,a.get('sec_uid',''),a.get('count',30))
        elif short in {'download_tasks','get_download_history','download_history','list_failed_downloads'}:
            data=db.list('jobs' if short in {'download_tasks','list_failed_downloads'} else 'assets',1000)
            if short=='list_failed_downloads':data=[x for x in data if x['state']=='failed']
            if short=='get_download_history':
                hidden=set(db.get('hidden_download_history',[]));data=[x for x in data if x['source_id'].isdigit() and x['id'] not in hidden]
            query=a.get('query','');result=[x for x in data if query in json.dumps(x,ensure_ascii=False)][a.get('offset',0):a.get('offset',0)+a.get('limit',100)]
        elif short=='get_download_settings':result=db.settings().model_dump()
        elif short in {'download_video','download_videos','download_user','download_liked','download_collected','download_liked_authors','download_mix','download_collection_folder'}:
            if a.get('confirm') is not True:raise ValueError('下载操作需要 confirm=true')
            if short=='download_video':ids=[a['input']]
            elif short=='download_videos':ids=a['aweme_ids']
            elif short in {'download_liked','download_collected','download_user'}:
                rows=await engine.platform.listing({'download_liked':'liked','download_collected':'collected','download_user':'user'}[short],account,a.get('sec_uid',''),a.get('count',30));ids=[x['id'] for x in rows]
            elif short in {'download_mix','download_collection_folder'}:
                from .platform import normalize
                body=await engine.platform.read_f2('mix' if short=='download_mix' else 'folder_videos',account,mix_id=a.get('series_id'),collects_id=a.get('collects_id'),count=a.get('count',20),cursor=a.get('cursor',0));ids=[m['id'] for m in normalize(body)]
            else:
                ids=[]
                for author in a.get('selected_sec_uids',[]):ids.extend(m['id'] for m in await engine.platform.listing('user',account,author,a.get('count',20)))
                if not a.get('selected_sec_uids'):raise ValueError('下载点赞作者作品时必须明确 selected_sec_uids')
            result={'job_ids':[db.job('download',{'input':i,'account':account}) for i in ids]}
        elif short in {'pause_download','resume_download','cancel_download','remove_download_task'}:
            if a.get('confirm') is not True:raise ValueError('修改任务需要 confirm=true')
            from .app import job_action
            result=await job_action(a['task_id'],{'pause_download':'pause','resume_download':'resume','cancel_download':'cancel','remove_download_task':'cancel'}[short])
        elif short=='update_download_settings':
            if a.get('confirm') is not True:raise ValueError('修改设置需要 confirm=true')
            from .core import Settings
            patch=a['patch'];mapped={('quality' if k=='download_quality' else 'concurrent_downloads' if k=='max_concurrent' else k):v for k,v in patch.items()}
            unsupported=set(mapped)-set(Settings.model_fields)
            if unsupported:raise Unsupported('这些偏好尚未适配，设置未更新：'+','.join(sorted(unsupported)))
            settings=Settings.model_validate({**db.settings().model_dump(),**mapped});db.set('settings',settings.model_dump());result=settings.model_dump()
        elif short in {'get_messages','get_friends','get_friend_status','get_notices','get_unread','get_friend_chat_state','get_im_connection_status'}:result=await engine.platform.read_social('notices' if short in {'get_notices','get_unread'} else 'messages',account,a.get('to_user_id',''))
        elif short in {'like_video','collect_video','follow_user','send_message','share_video','unfollow_user','send_image_message','send_video_message','publish_comment','reply_notice','like_comment'}:
            if a.get('confirm') is not True:raise ValueError('账号操作需要 confirm=true')
            action={'like_video':'like','collect_video':'collect','follow_user':'follow','send_message':'message','share_video':'share','unfollow_user':'unfollow','send_image_message':'send_image','send_video_message':'send_video','publish_comment':'comment','reply_notice':'comment','like_comment':'like_comment'}[short]
            # MCP cannot implicitly grant the account-action rules used by the AI.
            target=a.get('to_user_id') or a.get('aweme_id') or a.get('user_id') or a.get('uid') or a.get('sec_uid') or ''
            desired=a.get('liked',a.get('collected',a.get('follow',True)))
            if desired is False:action={'like':'unlike','collect':'uncollect','follow':'unfollow'}.get(action,action)
            text=a.get('text',a.get('content',a.get('input','')))
            asset_id=''
            if short=='send_image_message':
                import base64,io
                from starlette.datastructures import UploadFile
                from .app import upload
                encoded=a['image_data_url']
                if not encoded.startswith('data:image/') or ';base64,' not in encoded:raise ValueError('需要base64图片数据URL')
                raw=base64.b64decode(encoded.split(';base64,',1)[1],validate=True)
                if len(raw)>5*1024**2:raise ValueError('图片最多5MB')
                uploaded=await upload([UploadFile(file=io.BytesIO(raw),filename=a.get('file_name') or 'attachment.png')]);asset_id=uploaded['asset_ids'][0]
            elif short=='send_video_message':
                rows=db.query("SELECT id FROM assets WHERE path=? AND kind='video'",(str(Path(a['video_path']).resolve()),))
                if not rows:raise ValueError('视频必须已登记在资料库中')
                asset_id=rows[0]['id']
            import hashlib
            stable=a.get('request_id') or hashlib.sha256((now()[:10]+'|'+target+'|'+action+'|'+text+'|'+asset_id+'|'+a.get('comment_id','')).encode()).hexdigest()
            result=await engine.perform_action(account,action,target,text,db.settings().mcp_rule_id,False,stable,asset_id,a.get('comment_id',''))
        elif short=='check_download_files':result=[{'id':x['id'],'exists':Path(x['path']).exists()} for x in db.list('assets',100000)]
        elif short=='get_creator_monitor':result=[x for x in db.list('rules') if x['payload'].get('template')=='author']
        elif short in {'delete_download_history','clear_download_history','retry_failed_downloads','remove_failed_downloads','delete_download_files'}:
            if a.get('confirm') is not True:raise ValueError('此操作需要 confirm=true')
            if short in {'clear_download_history','delete_download_history'}:
                rows=db.query('SELECT id,source_id FROM assets') if short=='clear_download_history' else db.query('SELECT id,source_id FROM assets WHERE source_id=?',(a['aweme_id'],))
                hidden=set(db.get('hidden_download_history',[]));hidden.update(x['id'] for x in rows if x['source_id'].isdigit());db.set('hidden_download_history',list(hidden));result={'files_preserved':True,'library_preserved':True}
            elif short=='delete_download_files':
                result=[]
                for path in a['paths']:
                    rows=db.query('SELECT * FROM assets WHERE path=?',(str(Path(path).resolve()),))
                    if not rows:raise ValueError('只能删除资料库中登记的文件')
                    Path(rows[0]['path']).unlink(missing_ok=True);db.execute('DELETE FROM assets WHERE id=?',(rows[0]['id'],));result.append(rows[0]['id'])
            else:
                result=[]
                for identifier in a['failure_ids']:
                    if short=='retry_failed_downloads':db.update_job(identifier,'queued','等待重试')
                    else:db.execute("DELETE FROM jobs WHERE id=? AND state='failed'",(identifier,))
                    result.append(identifier)
        elif short in {'upsert_creator_monitor_target','remove_creator_monitor_target','update_creator_monitor','run_creator_monitor_now'}:
            if a.get('confirm') is not True:raise ValueError('修改监控需要 confirm=true')
            monitors=[r for r in db.list('rules') if r['payload'].get('template')=='author']
            if short=='upsert_creator_monitor_target':
                from .app import save_rule,Rule
                result=await save_rule('author:'+a['sec_uid'],Rule(name=a.get('nickname') or a['sec_uid'],template='author',account=account,enabled=a.get('enabled',False),author_id=a['sec_uid']))
            elif short=='remove_creator_monitor_target':db.execute('DELETE FROM rules WHERE id=?',('author:'+a['sec_uid'],));result={'ok':True}
            elif short=='run_creator_monitor_now':
                for rule in monitors:
                    if rule['enabled']:await engine.rule_tick(rule['id'])
                result={'checked':len(monitors)}
            else:
                for rule in monitors:
                    cfg=rule['payload'];cfg.update({k:v for k,v in a['patch'].items() if k in {'interval_seconds'}})
                    db.execute('UPDATE rules SET enabled=?,payload=? WHERE id=?',(int(a['patch'].get('enabled',rule['enabled'])),json.dumps(cfg),rule['id']))
                result={'updated':len(monitors)}
        elif short=='get_liked_authors':
            rows=await engine.platform.listing('liked',account,count=a.get('count',20));authors={x.get('author_id'):{'sec_uid':x.get('author_id'),'nickname':x.get('author')} for x in rows if x.get('author_id')};result=list(authors.values())
        elif short=='get_user_series':
            from .platform import walk
            body=await engine.platform.read_f2('posts',account,sec_user_id=a['sec_uid'],count=a.get('count',20),max_cursor=a.get('cursor',0));seen={}
            for node in walk(body):
                identifier=node.get('mix_id') or node.get('series_id')
                if identifier and any(k in node for k in ['mix_name','series_name','mix_info','desc']):seen[str(identifier)]={'id':str(identifier),'name':node.get('mix_name',node.get('series_name',node.get('desc',''))),'source':node}
            result=list(seen.values())
        elif short=='suggest_ai_interaction':
            from .ai import Draft
            result=(await engine.models.request('仅生成建议，不发送：'+json.dumps(a,ensure_ascii=False),Draft)).model_dump()
        else:raise Unsupported('独立实现尚未通过此工具的功能适配；未调用原版程序，也未返回模拟数据：'+name)
        return [TextContent(type='text',text=json.dumps({'success':True,'data':result},ensure_ascii=False,default=str))]
    except Exception as error:return [TextContent(type='text',text=json.dumps({'success':False,'message':str(error),'tool':name},ensure_ascii=False))]

manager=StreamableHTTPSessionManager(app=server,json_response=True,stateless=True,max_request_body_size=8*1024**2)
async def mcp_asgi(scope,receive,send):await manager.handle_request(scope,receive,send)
