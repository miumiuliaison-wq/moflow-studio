"""Automated 10-Video Realistic Silent Chinese Female College Student Content Factory.

Executes the approved 10-video slate with strict character consistency locked to
d:/末流/data/character_anchor_v2.png:
- Route A (7 daily/food/OOTD/study/goodnight clips, 7s):
    2021150820246495234 (Try-On) -> 2086109153915162626 (Minimax H3 I2V, 6-slot lock, NSFW LoRA=0)
- Route B (3 simple gesture dance clips, 8.5-9s):
    2021150820246495234 (Try-On) -> 2093305616809889794 (Minimax H3 Video Edit, NSFW LoRA=0)

Features:
- Full resumability (skips already-generated 01_dressed.png / final.mp4)
- Automatic 2x retry on transient RunningHub errorCode=1000
- Post-generation zero-cost CPU vision QC (audit_dance_video)
- MemoryStore logging + auto-generated Douyin/Kuaishou publish_guide.md
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.local_vision_qc import audit_dance_video
from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner

ANCHOR = ROOT / "data" / "character_anchor_v2.png"
OUT_BASE = ROOT / "data" / "outputs" / "college_10_batch"
AUTUMN = ROOT / "data" / "library" / "outfits" / "autumn_college_domestic_20"
JK = ROOT / "data" / "library" / "outfits" / "jk_domestic_20"
DANCES = ROOT / "data" / "library" / "dances" / "college_passed"


def build_slate() -> list[dict[str, Any]]:
    return [
        {
            "id": 1,
            "slug": "01_early_class",
            "slot": "周一 08:15",
            "title": "早八课间微困日常",
            "route": "daily_i2v",
            "seconds": 7,
            "outfit_tag": "autumn_grey_cardigan_jk",
            "scene_tag": "classroom_window",
            "garment": AUTUMN / "05_taobao_韩系早秋氛围感穿搭学院风针织衫女2025新款高级感百褶短裙两件套_headless.jpg",
            "dressed_reuse": None,
            "ref_video": None,
            "caption": "早八人的灵魂还在床上🫠 #女大学生日常 #早八穿搭 #甜妹",
            "bgm": "轻快治愈钢琴早安纯音乐（无歌词）",
            "prompt": (
                "image0: 纯第一人称手机前置摄像头平视近景自拍，iPhone原相机教室自然光直出质感，全程闭嘴不说话，画面中绝不出现任何手机或拍摄设备。"
                "image0中的清秀中国女大学生（保持100%一致的五官长相、自然鹅蛋脸、清透淡妆与柔顺黑色长发）身穿image0中的灰色学院白边V领针织开衫与百褶裙，"
                "安静坐在大学阶梯教室靠窗一侧的木质课桌前；背景是教室浅白色后墙、大片柔和自然晨光透过来的侧边窗户以及远处虚化的空课桌椅（背景绝不出现黑板和讲台，也无密集人群）。"
                "她一只手托着下巴微微偏头看着窗外发呆、眼皮略带一点早八刚醒的困意，轻轻眨眼后缓缓抬起另一只手自然把滑落耳侧的一缕长发撩到耳后，再缓缓转回正视前置镜头露出一点无奈又乖巧的邻家浅笑，呼吸起伏自然真实。"
            ),
        },
        {
            "id": 2,
            "slug": "02_dorm_gesture_1",
            "slot": "周二 19:30",
            "title": "宿舍上床下桌甜妹手势舞①",
            "route": "video_edit",
            "seconds": 9,
            "outfit_tag": "autumn_maillard_cardigan",
            "scene_tag": "dorm_desk_lowangle",
            "garment": AUTUMN / "03_1688_韩系美拉德雅丹风一套穿搭长袖毛衣连衣裙女2025早秋止步裙子秋冬-阿里巴_headless.jpg",
            "dressed_reuse": None,
            "ref_video": DANCES / "16_BV1cpsB6uEuZ_甜妹手势舞.mp4",
            "caption": "室友去洗澡偷偷录个手势舞✌️ #女大学生 #宿舍日常 #手势舞 #秋日穿搭",
            "bgm": "原视频节奏甜妹卡点热歌",
            "prompt": """subject_definitions:
视频1为源手势舞动作参考视频，严格保留原视频中女孩的全部手势舞双手与手指动作轨迹、节拍节奏、轻微点头律动与表情变化时序；
图片1为唯一目标人物与服装参考，100%严格保持图片1中中国女大学生的五官长相、自然鹅蛋脸、清透淡妆、黑色长发以及米白色软糯粗针毛衣开衫+深咖色百褶短裙穿搭，绝不换脸。

summary:
第一人称手机前置桌面低机位仰拍视角手势舞视频编辑：将视频1的人物与服装替换为图片1的女大学生及美拉德秋装，背景替换为真实中国大学女生“上床下桌”寝室，人物坐在床下书桌前正面对镜头跳同一套手势舞，全程闭嘴不说话，画面绝不出现手机。

retention_analysis:
视频1：motion_reference，严格保留手势舞的双手与手指编排、节拍与表情互动；彻底移除原视频户外草地背景、原人物、原服装与水印。
图片1：identity_and_outfit_reference，100%锁定人物面部一致性与米白粗针开衫+深咖短裙服装细节。

detailed_description:
[Shot 1] 0.00-9.00s，纯第一人称手机前置摄像头低机位微微仰拍的自拍视角（镜头静止在书桌高度略微向上拍，画面最底端隐约露出一点浅木色桌面边缘，画面中绝不出现任何手机或支架）；
图片1中的清秀中国女大学生穿着米白色软糯粗针毛衣开衫（长袖秋装），自然坐在自己“上床下桌”床铺下方的书桌前，胸上中近景居中正面对镜头；
身后紧挨着插满课本的下铺书架与挂着外套的白色宿舍衣柜，头后上方清晰可见上铺木质床板底面、蓝白金属护栏与浅色卡通床帘，顶部为宿舍日常柔和吸顶灯；
她全程闭嘴不说话，面带甜美乖巧的邻家浅笑直视镜头，严格复刻视频1的整套手势舞动作，双手在胸前与脸侧做出流畅可爱、节拍精准的手势，五指清晰无畸变，iPhone原相机宿舍实拍质感。

overall_soundscape:
保留安静自然的室内底噪。

non_diegetic_music:
保留原视频背景音乐与节拍。""",
        },
        {
            "id": 3,
            "slug": "03_milktea_share",
            "slot": "周三 15:40",
            "title": "下午窗边热奶茶美食分享",
            "route": "daily_i2v",
            "seconds": 7,
            "outfit_tag": "autumn_grey_knit_set",
            "scene_tag": "cafe_window_table",
            "garment": AUTUMN / "17_taobao_秋冬韩系新款韩版慵懒一整套气质时尚针织开衫两件套秋冬季套装裙_headless.jpg",
            "dressed_reuse": None,
            "ref_video": None,
            "caption": "没课的下午全靠这杯热奶茶续命🧋 #女大学生日常 #奶茶控 #秋冬穿搭",
            "bgm": "慵懒温柔下午茶 R&B 轻音乐",
            "prompt": (
                "image0: 真实手机放在桌面固定平视的半身近景短视频，iPhone原相机午后窗边自然光直出质感，全程闭嘴不说话，画面中绝不出现任何手机或拍摄设备。"
                "image0中的清秀中国女大学生（保持100%一致的五官长相、自然鹅蛋脸、清透淡妆与黑色长发）身穿image0中的深灰色坑条针织开衫与格纹衬衫叠穿领口袖口，"
                "惬意地坐在校园安静奶茶店靠窗的浅色木桌旁；背景是柔和午后阳光洒进来的玻璃窗、窗外虚化的绿树光斑与安静无人的室内木质墙面。"
                "她面前桌上放着一杯插着吸管的温热珍珠奶茶，她双手自然捧起奶茶杯低头轻抿了一小口，随即放下杯子眼神亮起来满足地轻轻点了一下头，唇角上扬对着镜头露出治愈甜美的邻家浅笑，手部动作简单自然无畸变。"
            ),
        },
        {
            "id": 4,
            "slug": "04_sunset_ootd",
            "slot": "周四 17:10",
            "title": "傍晚落日校园温柔秋装 OOTD",
            "route": "daily_i2v",
            "seconds": 7,
            "outfit_tag": "autumn_lace_cardigan_pink_skirt",
            "scene_tag": "campus_sunset_walkway",
            "garment": None,
            "dressed_reuse": ROOT / "data" / "outputs" / "dorm_hallway_hazy_ootd_edit" / "01_dressed.png",
            "ref_video": None,
            "caption": "今天的秋日夕阳刚刚好🌇 #秋日穿搭 #女大学生ootd #落日氛围感",
            "bgm": "温柔治愈夕阳吉他指弹曲",
            "prompt": (
                "image0: 真实手机低机位微微仰拍（腰部高度微仰）的七分中景校园实拍短视频，iPhone原相机黄金时刻逆光真实质感，全程闭嘴不说话，画面中绝不出现任何手机。"
                "image0中的清秀中国女大学生（保持100%一致的五官长相、自然鹅蛋脸、淡妆与黑色长发）完整身穿image0中的复古卡其米色系带蕾丝开衫、浅粉色百褶短裙与斜挎浅色小包，"
                "站在傍晚安静无人的大学校园林荫道栏杆旁；背景是柔和金黄色夕阳逆光照亮的秋叶树影与虚化的教学楼一角（背景零人群、安静干净），金色逆光在她的发丝边缘泛起柔和暖光。"
                "一阵轻柔秋风微微吹动发丝与裙摆，她一只手自然轻搭栏杆微微侧身展示温柔秋装穿搭，随后缓缓转回正面，顺手轻轻理了一下粉色百褶裙摆与耳侧长发，望着镜头露出温柔含蓄的初恋感浅笑。"
            ),
        },
        {
            "id": 5,
            "slug": "05_jk_gesture_2",
            "slot": "周五 20:45",
            "title": "粉色秋季长袖 JK 宿舍手势舞②",
            "route": "video_edit",
            "seconds": 8.5,
            "outfit_tag": "jk_pink_autumn_sailor",
            "scene_tag": "dorm_door_medium",
            "garment": JK / "07_1688_2023新款抚蝶女子秋季水手jk制服套装女套装高腰显瘦学生纯色日系-阿里_headless.jpg",
            "dressed_reuse": None,
            "ref_video": DANCES / "05_BV1xYeh6DEUy_想放假#琵琶曲手势舞.mp4",
            "caption": "周五终于熬出头啦！想放假~🎀 #jk制服 #女大学生 #手势舞",
            "bgm": "原视频轻快琵琶曲手势舞卡点BGM",
            "prompt": """subject_definitions:
视频1为源手势舞动作参考视频，严格保留原视频中女孩的整套手势舞手臂动作、手部节拍、轻微身体律动与中景正面构图；
图片1为唯一目标人物与服装参考，100%严格保持图片1中中国女大学生的五官长相、自然鹅蛋脸、清透淡妆、黑色长发与身材比例，完整身穿图片1中的浅樱花粉长袖秋季JK水手服、粉色蝴蝶结领结与深蓝色百褶短裙。

summary:
将视频1的人物与服装替换为图片1的清秀女大学生及浅粉秋季JK制服，保持自然室内白墙与宿舍门边生活化背景，全程闭嘴不说话，呈现真实的手机原相机女大学生宿舍周末手势舞。

retention_analysis:
视频1：motion_reference，严格保留手势舞节拍、肢体律动与简洁室内门边中景构图；完全移除原视频人物、原T恤牛仔裤与左上角文字水印。
图片1：identity_and_outfit_reference，100%锁定人物面部一致性与浅樱花粉长袖水手服+绀色百褶短裙套装细节。

detailed_description:
[Shot 1] 0.00-8.50s，手机固定平视中景实拍，iPhone原相机室内柔和暖白灯光直出质感，画面中绝不出现手机；
图片1中的清秀中国女大学生身穿浅樱花粉长袖JK水手服、粉色大蝴蝶结与绀色百褶短裙，站在中国大学女生宿舍干净的白墙与宿舍门边（门后贴着一小张可爱日系贴纸，接地气宿舍实景）；
她全程闭嘴不说话，面带周末放假般开心灵动的甜美微笑正面对镜头，严格复刻视频1的整套手势舞动作，双手动作干净利落、五指自然清晰无畸变，百褶裙与粉色蝴蝶结随身体轻快律动自然摆动。

overall_soundscape:
保留安静自然的室内底噪。

non_diegetic_music:
保留原视频背景音乐与节拍。""",
        },
        {
            "id": 6,
            "slug": "06_cake_share",
            "slot": "周六 14:20",
            "title": "周末草莓小蛋糕甜品分享",
            "route": "daily_i2v",
            "seconds": 7,
            "outfit_tag": "autumn_navy_cable_cardigan",
            "scene_tag": "dorm_desk_dessert",
            "garment": AUTUMN / "06_taobao_秋装搭配一整套俏皮活泼小个子韩剧学院风针织开衫短裙两件套装女_虎窝淘_headless.jpg",
            "dressed_reuse": None,
            "ref_video": None,
            "caption": "周末奖励自己一块草莓小蛋糕🍰 #甜品治愈一切 #女大学生日常 #周末快乐",
            "bgm": "俏皮可爱治愈轻音乐",
            "prompt": (
                "image0: 真实手机立在书桌对角微微俯拍的半身近景短视频，iPhone原相机午后室内自然光直出质感，全程闭嘴不说话，画面中绝不出现任何手机或拍摄设备。"
                "image0中的清秀中国女大学生（保持100%一致的五官长相、自然鹅蛋脸、淡妆与黑色长发）身穿image0中的藏青色麻花短款针织开衫、白色打底与灰色短裙，"
                "开心放松地坐在大学女生宿舍整洁的木质书桌前，背景是柔和虚化的宿舍浅色床帘、书架与午后窗光。"
                "她面前桌面放着一盒精致的奶油草莓小蛋糕，她手拿银色小叉子轻轻挖起一小块沾着奶油的草莓蛋糕，带着炫耀的俏皮眼神微微举向镜头展示了一下，随即开心地微微歪头抿嘴弯眼甜笑，动作简洁流畅、手指自然无畸变。"
            ),
        },
        {
            "id": 7,
            "slug": "07_library_study",
            "slot": "周日 16:00",
            "title": "图书馆安静窗边自习抬眼",
            "route": "daily_i2v",
            "seconds": 7,
            "outfit_tag": "autumn_blue_grey_knit",
            "scene_tag": "library_window_desk",
            "garment": AUTUMN / "15_taobao_2026秋冬装一整套巨好看的甜美温柔学院风针织开衫超好看冬裙套装_headless.jpg",
            "dressed_reuse": None,
            "ref_video": None,
            "caption": "假装认真学习的一天📖 #图书馆日常 #氛围感 #女大学生",
            "bgm": "翻书白噪音 + 极轻治愈钢琴",
            "prompt": (
                "image0: 真实手机斜放在书桌一角拍摄的斜侧45度半身近景短视频，iPhone原相机午后窗边侧逆光真实质感，全程闭嘴不说话，画面中绝不出现任何手机。"
                "image0中的清秀中国女大学生（保持100%一致的五官长相、自然鹅蛋脸、清透淡妆与黑色长发）身穿image0中的灰蓝色软糯针织开衫，"
                "安静坐在大学图书馆靠窗的木质自习长桌前，桌角摆着摊开的笔记本、中性笔和透明水杯；背景是柔和午后阳光透过百叶窗照进来的虚化木质书架（背景安静无路人干扰）。"
                "前3秒她低着头专注安静地用右手轻轻翻过一页书，微风感阳光落在她的睫毛与发丝上；随后她像是察觉到镜头，缓缓抬起眼眸转头望向镜头，眼神清澈温柔地微微弯眼害羞浅笑了一下，再轻轻低下头继续看书。"
            ),
        },
        {
            "id": 8,
            "slug": "08_jk_room_ootd",
            "slot": "周一 21:20",
            "title": "经典红领结 JK 宿舍床边 OOTD",
            "route": "daily_i2v",
            "seconds": 7,
            "outfit_tag": "jk_classic_red_tie_heisi",
            "scene_tag": "dorm_aisle_evening",
            "garment": JK / "10_1688_原创JK制服穿搭2026新款三本水手服上衣搭配同色百褶裙软妹套装女-阿里_headless.jpg",
            "dressed_reuse": None,
            "ref_video": None,
            "caption": "衣柜翻出来的压箱底水手服✨ #jk穿搭 #女大学生日常 #氛围感",
            "bgm": "日系轻甜氛围感纯电音",
            "prompt": (
                "image0: 真实手机低机位微微仰拍（腰部高度）的七分中景宿舍实拍短视频，iPhone原相机夜晚柔和室内光质感，带一丝自然轻微朦胧感，全程闭嘴不说话，画面中绝不出现任何手机。"
                "image0中的清秀中国女大学生（保持100%一致的五官长相、自然鹅蛋脸、淡妆与黑色长发）完整身穿image0中的经典白三本JK水手服、酒红色领结、深蓝百褶短裙与黑丝，"
                "独自站在干净温馨的中国大学女生宿舍过道中间（两侧是上床下桌、浅色床帘、书桌台灯与柔和暖白宿舍灯光，无其他室友入镜）。"
                "她先双手自然轻轻理平胸前的酒红领结，随后原地非常轻巧地微微侧转半个身位顺手抚平百褶裙摆展示穿搭线条，再转回正面望向低机位镜头轻轻眨眼露出乖巧甜美的微笑，动作轻缓流畅、服装与五官全程稳定无畸变。"
            ),
        },
        {
            "id": 9,
            "slug": "09_jk_gesture_3",
            "slot": "周三 20:10",
            "title": "薄荷绿 JK 近景戳脸甜妹手势舞③",
            "route": "video_edit",
            "seconds": 9,
            "outfit_tag": "jk_mint_polkadot_sailor",
            "scene_tag": "dorm_desk_closeup",
            "garment": JK / "19_taobao_抚蝶女子薄荷白巧jk制服套装水手服女正统日系学院风百褶裙jk裙_headless.jpg",
            "dressed_reuse": None,
            "ref_video": DANCES / "01_BV1D35G6WEpG_舌头吐早了#女大学生_#甜妹_#这个手势舞包甜的.mp4",
            "caption": "这个手势舞包甜的🍬 #甜妹 #女大学生 #jk制服 #手势舞",
            "bgm": "原视频甜系戳脸手势舞热歌",
            "prompt": """subject_definitions:
视频1为源近景手势舞动作参考视频，严格保留原视频中女孩的全部手部戳脸、比心、可爱手势动作轨迹、节拍节奏与俏皮微表情时序；
图片1为唯一目标人物与服装参考，100%严格保持图片1中中国女大学生的五官长相、自然鹅蛋脸、清透淡妆、黑色长发以及薄荷绿奶白波点领结JK水手服穿搭。

summary:
第一人称前置近景自拍手势舞视频编辑：将视频1的人物与羽绒服替换为图片1中的清秀女大学生及薄荷绿奶白波点领结JK水手服，背景替换为温馨的中国大学女生宿舍书桌与上床下桌床帘背景，全程闭嘴不说话，画面绝不出现手机。

retention_analysis:
视频1：motion_reference，严格保留近景自拍手势舞的手指动作、节拍与俏皮表情；移除原视频人物、黑色羽绒服与原走廊背景。
图片1：identity_and_outfit_reference，100%锁定人物面部一致性与薄荷绿奶白水手服领口波点蝴蝶结细节。

detailed_description:
[Shot 1] 0.00-9.00s，纯第一人称手机前置摄像头近景自拍视角，iPhone原相机柔和室内灯光直出质感，画面中绝不出现手机；
图片1中的清秀中国女大学生身穿薄荷绿奶白领边与波点蝴蝶结JK水手服，坐在宿舍书桌前近景正面对镜头，头后背景可见宿舍上床下桌的浅色床帘、书架一角与柔和暖白宿舍灯光；
她全程闭嘴不说话，严格复刻视频1的可爱戳脸与近景手势舞动作，眼神灵动水润、带着乖巧俏皮的邻家微笑看向前置镜头，五指清晰流畅无畸变。

overall_soundscape:
保留安静自然的室内底噪。

non_diegetic_music:
保留原视频背景音乐与节拍。""",
        },
        {
            "id": 10,
            "slug": "10_goodnight_curtain",
            "slot": "周五 22:50",
            "title": "宿舍床帘暖灯晚安自拍",
            "route": "daily_i2v",
            "seconds": 7,
            "outfit_tag": "winter_jk_cozy_knit",
            "scene_tag": "dorm_bed_curtain_night",
            "garment": None,
            "dressed_reuse": ROOT / "data" / "outputs" / "winter_jk_h3_selfie_10s" / "01_dressed.png",
            "ref_video": None,
            "caption": "困啦，今晚不熬夜了晚安🌙 #宿舍晚安 #女大学生日常 #治愈",
            "bgm": "温柔安静晚安纯音乐",
            "prompt": (
                "image0: 纯第一人称手机前置摄像头手持微俯拍近景自拍，iPhone原相机夜晚暖光真实直出质感，全程闭嘴不说话，画面中绝不出现任何手机或拍摄设备。"
                "image0中的清秀中国女大学生（保持100%一致的五官长相、自然鹅蛋脸、清透淡妆与柔和散落的黑色长发）身穿image0中的深色学院针织开衫，"
                "舒适地半靠在大学女生宿舍床铺的柔软纯棉枕头上，四周被浅米色遮光宿舍床帘围合出安静私密的温馨小窝，身上盖着柔软浅色棉被，床头一盏柔和暖黄小夜灯轻轻照亮她的脸庞与发丝。"
                "她眼神困倦而温柔地看着前置镜头，带着一点想睡觉的慵懒感轻轻揉了一下眼角，随后自然放下手对着镜头非常轻柔地小幅度挥了挥手道晚安，露出安心甜美的微笑，轻微自然手持晃动，无畸变。"
            ),
        },
    ]


def build_video_edit_nodes(video_url: str, image_url: str, prompt: str, seconds: float) -> list[dict[str, str]]:
    return [
        {"nodeId": "275", "fieldName": "video", "fieldValue": video_url},
        {"nodeId": "275", "fieldName": "skip_first_frames", "fieldValue": "0"},
        {"nodeId": "244", "fieldName": "text", "fieldValue": prompt},
        {"nodeId": "247", "fieldName": "value", "fieldValue": str(seconds)},
        {"nodeId": "251", "fieldName": "value", "fieldValue": "480"},
        {"nodeId": "285", "fieldName": "lora_name", "fieldValue": "MysticXXX_MMH3-V1.safetensors"},
        {"nodeId": "285", "fieldName": "strength_model", "fieldValue": "0"},
        {"nodeId": "293", "fieldName": "image", "fieldValue": image_url},
    ]


def write_publish_guide(slate: list[dict[str, Any]], results: list[dict[str, Any]], out_path: Path) -> None:
    res_map = {r["id"]: r for r in results}
    lines = [
        "# 女大学生账号 10 条无口播日常视频 — 抖音/快手发布排期表\n",
        "| # | 建议时段 | 主题 | 路由/时长 | 成品路径 | 建议文案 | BGM方向 | 本地QC | 消耗积分 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for item in slate:
        r = res_map.get(item["id"], {})
        vid = r.get("video_path", "(待生成)")
        qc_str = f"face={r.get('qc', {}).get('single_face_ratio', '-')}" if r.get("qc") else "-"
        pts = f"{r.get('total_points', 0):.2f}" if r else "-"
        lines.append(
            f"| {item['id']:02d} | {item['slot']} | {item['title']} | `{item['route']}` · {item['seconds']}s "
            f"| `{vid}` | {item['caption']} | {item['bgm']} | {qc_str} | {pts} |"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description="女大学生账号全托管 10 条真实无口播视频批量生产线")
    p.add_argument("--only", type=int, nargs="*", default=None, help="只跑指定编号（例如 --only 1 2 3）")
    p.add_argument("--dry-run", action="store_true", help="仅校验全部素材路径与节点参数，不提交云端任务")
    args = p.parse_args()

    slate = build_slate()
    selected = [x for x in slate if (not args.only or x["id"] in args.only)]

    OUT_BASE.mkdir(parents=True, exist_ok=True)
    log_file = OUT_BASE / "run.log"
    summary_path = OUT_BASE / "batch_summary.json"
    guide_path = OUT_BASE / "publish_guide.md"

    def log(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    # Dry-run validation
    errors: list[str] = []
    if not ANCHOR.exists():
        errors.append(f"Missing anchor: {ANCHOR}")
    for item in selected:
        if item["dressed_reuse"]:
            if not Path(item["dressed_reuse"]).exists():
                errors.append(f"#{item['id']} missing reused dressed image: {item['dressed_reuse']}")
        elif not item["garment"] or not Path(item["garment"]).exists():
            errors.append(f"#{item['id']} missing garment: {item['garment']}")
        if item["route"] == "video_edit":
            if not item["ref_video"] or not Path(item["ref_video"]).exists():
                errors.append(f"#{item['id']} missing ref_video: {item['ref_video']}")
            nodes = build_video_edit_nodes("v.mp4", "i.png", item["prompt"], item["seconds"])
            assert any(n["nodeId"] == "285" and n["fieldName"] == "strength_model" and n["fieldValue"] == "0" for n in nodes)
        else:
            nodes = WorkflowRunner.build_daily_i2v_nodes("i.png", item["prompt"], seconds=int(item["seconds"]))
            assert any(n["nodeId"] == "199" and n["fieldName"] == "strength_model" and n["fieldValue"] == "0" for n in nodes)
            assert any(n["nodeId"] == "159" and n["fieldName"] == "strength_model" and n["fieldValue"] == "0" for n in nodes)

    if errors:
        for e in errors:
            print("[ERROR]", e, flush=True)
        sys.exit(1)

    if args.dry_run:
        write_publish_guide(slate, [], guide_path)
        print(f"[DRY-RUN OK] 校验通过 {len(selected)}/{len(slate)} 条：全部服装/定妆照/手势舞路径存在，NSFW LoRA=0，节点合法。", flush=True)
        print(f"[DRY-RUN OK] 发布排期表模板已生成：{guide_path}", flush=True)
        return

    runner = WorkflowRunner()
    mem = MemoryStore()
    results: list[dict[str, Any]] = []
    if summary_path.exists():
        try:
            old = json.loads(summary_path.read_text(encoding="utf-8"))
            results = old.get("items", [])
        except Exception:
            results = []
    by_id = {r["id"]: r for r in results}

    log(f"=== 开始批量生产 {len(selected)} 条女大学生真实无口播视频 -> {OUT_BASE} ===")
    with httpx.Client(timeout=180, trust_env=False) as client:
        for item in selected:
            vid_dir = OUT_BASE / item["slug"]
            vid_dir.mkdir(parents=True, exist_ok=True)
            dressed_path = vid_dir / "01_dressed.png"
            final_mp4 = vid_dir / "final.mp4"
            item_pts = 0.0
            step1_tid = ""
            step2_tid = ""

            if final_mp4.exists() and final_mp4.stat().st_size > 100_000 and item["id"] in by_id:
                log(f"[SKIP #{item['id']:02d}] 已存在成品：{final_mp4}")
                continue

            log(f"\n--- [#{item['id']:02d}/10] {item['title']} ({item['route']} · {item['seconds']}s) ---")
            try:
                # Step 1: Dress or reuse
                if item["dressed_reuse"]:
                    dressed_path = Path(item["dressed_reuse"])
                    log(f"  [Step 1] 复用已验收定妆照：{dressed_path}")
                elif dressed_path.exists() and dressed_path.stat().st_size > 50_000:
                    log(f"  [Step 1] 复用断点定妆照：{dressed_path}")
                else:
                    g_up = runner.upload(client, Path(item["garment"]))
                    a_up = runner.upload(client, ANCHOR)
                    dress_nodes = [
                        {"nodeId": "81", "fieldName": "image", "fieldValue": g_up},
                        {"nodeId": "76", "fieldName": "image", "fieldValue": a_up},
                        {"nodeId": "160", "fieldName": "index", "fieldValue": "1"},
                    ]
                    step1_tid = runner.submit(client, "2021150820246495234", dress_nodes)
                    log(f"  [Step 1] 万能换衣提交 taskId={step1_tid}")
                    r1 = runner.poll_and_download(client, step1_tid, dressed_path)
                    p1 = float(r1.get("charged_points") or 0)
                    item_pts += p1
                    log(f"  [Step 1] 完成：{dressed_path.name} ({p1:.2f} pts)")

                # Step 2: Video generation with 2x retry on transient cloud error
                d_up = runner.upload(client, dressed_path)
                r2: dict[str, Any] = {}
                for attempt in range(1, 4):
                    try:
                        if item["route"] == "video_edit":
                            v_up = runner.upload(client, Path(item["ref_video"]))
                            nodes = build_video_edit_nodes(v_up, d_up, item["prompt"], item["seconds"])
                            app_id = "2093305616809889794"
                        else:
                            nodes = runner.build_daily_i2v_nodes(d_up, item["prompt"], seconds=int(item["seconds"]), optimize_prompt=False)
                            app_id = "2086109153915162626"
                        step2_tid = runner.submit(client, app_id, nodes)
                        log(f"  [Step 2 try {attempt}] 提交 {app_id} taskId={step2_tid}")
                        r2 = runner.poll_and_download(client, step2_tid, final_mp4)
                        break
                    except Exception as err:
                        log(f"  [WARN try {attempt}] {err}")
                        if attempt == 3:
                            raise
                        time.sleep(5)

                p2 = float(r2.get("charged_points") or 0)
                item_pts += p2
                qc = audit_dance_video(final_mp4, min_duration=4.0, max_duration=20.0, require_vertical=True, use_ollama=False)
                log(f"  [Step 2] 完成：{final_mp4} ({p2:.2f} pts) | QC dur={qc.get('duration')}s face={qc.get('single_face_ratio')}")

                mem.record_publish({
                    "route": item["route"],
                    "topic": item["title"],
                    "outfit_tag": item["outfit_tag"],
                    "scene_tag": item["scene_tag"],
                    "reference_video": str(item["ref_video"]) if item["ref_video"] else "",
                    "output_path": str(final_mp4),
                    "charged_points": round(item_pts, 2),
                    "task_ids": [t for t in (step1_tid, step2_tid) if t],
                    "notes": item["caption"],
                })
                rec = {
                    "id": item["id"],
                    "slug": item["slug"],
                    "title": item["title"],
                    "slot": item["slot"],
                    "route": item["route"],
                    "status": "SUCCESS",
                    "dressed_path": str(dressed_path),
                    "video_path": str(final_mp4),
                    "step1_taskId": step1_tid,
                    "step2_taskId": step2_tid,
                    "total_points": round(item_pts, 2),
                    "caption": item["caption"],
                    "bgm": item["bgm"],
                    "qc": qc,
                }
                (vid_dir / "result.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
                by_id[item["id"]] = rec
            except Exception as e:
                log(f"  [FAIL #{item['id']:02d}] {e}")
                by_id[item["id"]] = {
                    "id": item["id"],
                    "slug": item["slug"],
                    "title": item["title"],
                    "status": "FAILED",
                    "error": str(e),
                    "total_points": round(item_pts, 2),
                }

            ordered = [by_id[k] for k in sorted(by_id)]
            total_pts = round(sum(float(x.get("total_points") or 0) for x in ordered), 2)
            ok_cnt = sum(1 for x in ordered if x.get("status") == "SUCCESS")
            summary_path.write_text(
                json.dumps(
                    {
                        "completed": ok_cnt,
                        "total_target": len(slate),
                        "total_points_used": total_pts,
                        "items": ordered,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            write_publish_guide(slate, ordered, guide_path)

    log(f"\n=== BATCH FINISHED: {ok_cnt}/{len(slate)} 成功，总消耗 {total_pts:.2f} pts ===")


if __name__ == "__main__":
    main()
