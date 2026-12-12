"""10-Video Realistic College-Girl Content Batch V2 (50/50 Split: 5 Dance + 5 Selfie/Park).

- 5 Dance / Gesture Dance Videos via RunningHub 2085254849725251585
  (Hailuo H3 High Adherence Video Editing, 1024px longest side, 216 frames = 9s, 4step realism LoRA=1)
- 5 Realistic Selfie / Park Walk / Cute-Pose Videos via RunningHub 2086109153915162626
  (Minimax H3 I2V, 6-slot anchor lock, 7-8s, NSFW LoRAs=0)
- Strict character face consistency locked to character_anchor_v2.png via 2021150820246495234 try-on
- Varied hairstyles across all 10 videos (ponytail, twin braids, half-up bow, high bun, twin tails, claw clip, etc.)
- Natural blurred passersby in public outdoor park/campus locations
- Ultra-detailed prompts with explicit camera orientation, spatial layout, lighting, and beat-by-beat silent motion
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

from backend.ai_realism_gate import audit_realism
from backend.local_vision_qc import audit_dance_video
from backend.memory_store import MemoryStore
from backend.prompt_library import PromptCompiler
from backend.workflow_runner import WorkflowRunner

ANCHOR = ROOT / "data" / "character_anchor_v2.png"
OUT_BASE = ROOT / "data" / "outputs" / "college_10_v2"
AUTUMN = ROOT / "data" / "library" / "outfits" / "autumn_college_domestic_20"
JK = ROOT / "data" / "library" / "outfits" / "jk_domestic_20"
DANCES = ROOT / "data" / "library" / "dances" / "college_passed"
BATCH_V1 = ROOT / "data" / "outputs" / "college_10_batch"


def build_slate() -> list[dict[str, Any]]:
    return [
        # 01 - SELFIE (2086109153915162626): 公园秋日散步手持自拍卖萌 | 高马尾
        {
            "id": 1,
            "slug": "01_park_walk_selfie_ponytail",
            "type": "selfie",
            "title": "公园银杏步道散步手持自拍卖萌",
            "hairstyle": "元气高马尾+轻薄八字刘海",
            "outfit_tag": "autumn_maillard_cardigan",
            "scene_tag": "park_autumn_walkway_passersby",
            "seconds": 8,
            "garment": None,
            "dressed_reuse": BATCH_V1 / "02_dorm_gesture_1" / "01_dressed.png",
            "ref_video": None,
            "caption": "秋天的公园太适合出来散步啦🍂 #公园散步 #自拍 #女大学生日常 #高马尾",
            "bgm": "轻快秋日散步吉他纯音乐",
            "prompt": (
                "image0: 【机位与方位】第一人称手机前置摄像头手持自拍视角（镜头位于人物右前方约60厘米处，略高于视线5度微微俯拍，随脚步产生极其真实自然的手持微晃），"
                "iPhone原相机午后自然光直出质感，全程闭嘴不说话，画面中绝不出现手机或自拍杆。"
                "【人物与发型服装】image0中的清秀中国女大学生（保持100%完全一致的五官长相、自然鹅蛋脸、清透淡妆与柔和肤质），将黑色长发扎成一个青春利落的高马尾，额前留着自然微卷的轻薄八字碎发随微风轻晃；"
                "身穿image0中的米白色软糯粗针毛衣开衫、白色内搭、深咖色百褶短裙与复古棕色斜挎包。"
                "【场景方位与路人细节】她正沿着城市公园铺着浅灰透水砖的秋日林荫步道向前缓缓散步：画面左侧是金黄微泛绿的银杏树排与低矮灌木丛，树影斑驳洒在地面与她的肩头；"
                "画面右侧是开阔草坪、深色木质长椅与远处公园小亭；画面左后方约8米处和右后方约12米处，各有2-3位穿着日常秋装、景深柔和虚化的路人（一对慢走情侣与一位遛弯阿姨）沿步道相向或同向自然走过，绝不抢镜但极富真实生活气息；"
                "下午三点半温暖的斜射自然日光从画面左上方45度照亮她的侧脸与马尾发丝边缘。"
                "【分段动作时序】0-2.5秒：她一边轻快迈步前行，一边转头看向右前方的自拍镜头，唇角扬起清甜笑意，马尾随步伐在脑后轻摆；"
                "2.5-5.5秒：她放慢脚步，左手自然举到右脸颊旁比出一个可爱的剪刀手耶并俏皮地微微歪头，同时轻轻鼓起一点腮帮卖萌眨了一下左眼；"
                "5.5-8.0秒：她自己被逗笑般松开表情眉眼弯弯地浅笑起来，自然放下手顺势轻轻拨了一下被风吹乱的额前碎发继续向前走，五官与手指全程自然清晰无畸变。"
            ),
        },
        # 02 - DANCE (2085254849725251585): 宿舍上床下桌手势舞 | 高丸子头
        {
            "id": 2,
            "slug": "02_dorm_desk_dance_bun",
            "type": "dance",
            "title": "宿舍上床下桌慵懒丸子头手势舞",
            "hairstyle": "慵懒高丸子头+两侧八字碎发",
            "outfit_tag": "autumn_grey_knit_set",
            "scene_tag": "dorm_desk_lowangle",
            "frames": 216,
            "garment": AUTUMN / "17_taobao_秋冬韩系新款韩版慵懒一整套气质时尚针织开衫两件套秋冬季套装裙_headless.jpg",
            "dressed_reuse": None,
            "ref_video": DANCES / "16_BV1cpsB6uEuZ_甜妹手势舞.mp4",
            "caption": "寝室扎个丸子头随便跳个手势舞✌️ #宿舍日常 #手势舞 #女大学生",
            "bgm": "原视频甜妹手势舞卡点热歌",
            "prompt": """subject_definitions:
r34l1sm，视频1为源手势舞动作参考视频，保留原视频中女孩的手势舞动作节拍、手臂手指轨迹与正面胸上中近景构图；
<Subject 1> 是 < Picture 1 > 中展示的中国女大学生，其五官长相、自然鹅蛋脸、清透淡妆与身材比例与 < Picture 1 > 100%完全一致，发型改为青春随性的慵懒高丸子头配耳侧自然散落的八字碎发，身穿 < Picture 1 > 中的深灰色坑条针织开衫与蓝白格纹衬衫叠穿领口袖口。

summary:
将视频1的主角替换为 <Subject 1>，并将户外草地背景彻底替换为真实中国大学女生“上床下桌”寝室室内环境，机位呈现桌面低机位微微仰拍的第一人称自拍感，全程闭嘴不说话，画面绝不出现手机。

retention_analysis:
视频1：motion_reference，严格继承原视频主角双手在胸前与脸侧的整套手势舞编排、节拍节奏与可爱表情时序；彻底移除原视频户外草地背景、原人物、吊带裙与左上角水印。
< Picture 1 >：identity_and_outfit_reference，100%锁定面部五官一致性与深灰针织开衫+格纹衬衫领口袖口穿搭细节，发型切换为自然慵懒高丸子头。

detailed_description:
【机位与方位】固定机位放置在书桌平面高度微微向上仰拍约8度，画面最底端边缘隐约可见一细条浅原木色书桌边沿，主角位于画面正中偏下位置，胸上中近景构图，iPhone前置原相机室内实拍质感，无任何手机或支架出镜。
【场景空间细节】真实的中国大学女生四人寝“上床下桌”：人物正后方是插满课本、笔记本与白色收纳盒的木质下铺书架；画面左侧是半开的白色宿舍衣柜，内部隐约挂着深浅不一的秋冬季外套；人物头顶正后上方清晰可见上铺原木床板底面、蓝白配色金属护栏以及拉着的可爱浅米色小熊印花遮光床帘；画面右侧边缘可见相邻室友的上床下桌铁架与灰白色床帘；顶部白色天花板柔和的偏冷白宿舍吸顶灯与桌面小台灯共同均匀照亮面部与针织纹理。
【动作与表情】从0秒至9秒，她全程闭嘴不说话，面对镜头带着乖巧甜美的邻家笑意，精准自然地完成视频1的整套手势舞动作，双手手指张合清晰、五指无畸变，丸子头碎发与深灰毛衣袖口随动作自然微动。

overall_soundscape:
保留安静自然的室内底噪，同步原视频节奏背景音乐。""",
        },
        # 03 - SELFIE (2086109153915162626): 公园湖边木栈道散步自拍卖萌 | 双低麻花辫
        {
            "id": 3,
            "slug": "03_lakeside_selfie_braids",
            "type": "selfie",
            "title": "公园湖边栈道微风自拍比心卖萌",
            "hairstyle": "温柔双低麻花辫+米色细发绳",
            "outfit_tag": "autumn_lace_cardigan_pink_skirt",
            "scene_tag": "park_lakeside_boardwalk_passersby",
            "seconds": 7,
            "garment": None,
            "dressed_reuse": ROOT / "data" / "outputs" / "dorm_hallway_hazy_ootd_edit" / "01_dressed.png",
            "ref_video": None,
            "caption": "吹着湖风心情好好呀💗 #公园拍照 #双麻花辫 #甜妹自拍 #秋装",
            "bgm": "温柔清甜微风轻音乐",
            "prompt": (
                "image0: 【机位与方位】第一人称手机前置摄像头手持近景自拍（镜头在人物左前方约55厘米处与视线平齐，带自然轻微手持呼吸晃动），"
                "iPhone原相机户外柔和晴天自然光质感，全程闭嘴不说话，画面绝不出现手机。"
                "【人物与发型服装】image0中的清秀中国女大学生（100%锁定完全一致的五官长相、自然鹅蛋脸、清透淡妆），黑色长发编成两条蓬松温柔的低双麻花辫自然垂在左右胸前，发尾系着细小浅米色蝴蝶结发绳，鬓角留有柔软碎发；"
                "身穿image0中的复古卡其米色系带蕾丝花边开衫、浅粉色内搭与浅粉色百褶短裙，肩挎浅色小包。"
                "【场景方位与路人细节】她站在城市公园靠湖的浅棕色防腐木栈道边缓慢踱步并停下自拍：画面右侧是波光粼粼的微风湖面与岸边垂柳、芦苇；画面左侧是深灰色金属木纹护栏与沿湖绿化带；"
                "栈道后方10-15米远处自然有2位模糊的公园游人与一位慢跑路人沿湖边走过，增添真实公共公园氛围；柔和的自然天光从右上方漫射照亮面部，湖面反光在眼眸里映出清澈眼神光。"
                "【分段动作时序】0-2.0秒：她站在湖边护栏旁，微风轻拂起双麻花辫发丝，她先看着湖面方向轻轻回头望向镜头露出温柔浅笑；"
                "2.0-4.8秒：她将右手抬到下巴下方轻轻比出一个小巧的韩式指尖比心，头向右侧微微倾斜10度，眼睛弯成月牙俏皮卖萌；"
                "4.8-7.0秒：她有点不好意思地轻轻吐了下舌尖又立刻抿嘴笑开，顺手轻轻拢了一下左胸前的麻花辫，自然生动无畸变。"
            ),
        },
        # 04 - DANCE (2085254849725251585): 公园林荫广场秋季粉JK手势舞 | 俏皮高双马尾
        {
            "id": 4,
            "slug": "04_park_plaza_jk_dance_twintails",
            "type": "dance",
            "title": "公园石板广场秋季粉JK双马尾手势舞",
            "hairstyle": "元气俏皮高双马尾+粉色丝带",
            "outfit_tag": "jk_pink_autumn_sailor",
            "scene_tag": "park_plaza_passersby",
            "frames": 216,
            "garment": JK / "07_1688_2023新款抚蝶女子秋季水手jk制服套装女套装高腰显瘦学生纯色日系-阿里_headless.jpg",
            "dressed_reuse": None,
            "ref_video": DANCES / "05_BV1xYeh6DEUy_想放假#琵琶曲手势舞.mp4",
            "caption": "周末穿粉JK来公园跳个想放假手势舞🎀 #jk制服 #双马尾 #手势舞",
            "bgm": "原视频琵琶曲甜妹手势舞BGM",
            "prompt": """subject_definitions:
r34l1sm，视频1为源手势舞动作参考视频，严格保留原视频中女孩的整套手臂摆动、手指节拍、身体轻快律动与正面七分中景构图；
<Subject 1> 是 < Picture 1 > 中展示的中国女大学生，五官长相、自然鹅蛋脸、清透淡妆与身材比例与 < Picture 1 > 100%完全一致，发型改为青春活泼的齐肩高双马尾并系着浅粉色细丝带，身穿 < Picture 1 > 中的浅樱花粉长袖秋季JK水手服、粉色大蝴蝶结领结与深蓝色百褶短裙。

summary:
将视频1的主角与背景完整替换为 <Subject 1> 在午后城市公园安静石板小广场跳同一套轻快手势舞，远景自然有2-3位模糊散步路人经过，真实手机支架低腰高度平视直出质感，全程闭嘴不说话。

retention_analysis:
视频1：motion_reference，严格复刻原视频主角的整套手势舞节拍、肢体律动与流畅切换；完全移除原室内墙门背景、原人物、白T恤牛仔裤与左上角文字水印。
< Picture 1 >：identity_and_outfit_reference，100%锁定面部五官一致性与浅樱花粉长袖水手服+绀色百褶短裙套装。

detailed_description:
【机位与方位】手机固定架在腰部高度平视微微仰拍约5度，人物居中站立呈七分中景构图，iPhone后置原相机自然光真实直出质感，画面绝不出现拍摄设备。
【场景方位与路人细节】午后三点的城市公园开阔浅灰花岗岩石板小广场一角：画面正后方约6米处是低矮石阶与成片秋日绿黄相间的梧桐与灌木花坛；画面左侧可见公园浅色长椅与林荫小径，远处小径上自然有2-3位模糊虚化的散步市民与背双肩包的学生缓缓走过；画面右侧是柔和虚化的草坪与秋日暖阳树影，斜射的午后自然阳光从右后方照亮她的双马尾边缘与百褶裙褶皱。
【动作与表情】从0秒至9秒，她全程闭嘴不说话，面带灵动甜美的元气笑容直视镜头，精准复刻视频1的整套手势舞动作，双马尾与粉色领结、深蓝百褶裙摆随轻快节拍自然摆动，五指与四肢流畅清晰无畸变。

overall_soundscape:
保留微弱真实的公园户外微风环境音，同步原视频节奏背景音乐。""",
        },
        # 05 - SELFIE (2086109153915162626): 宿舍穿衣镜前真实举手机对镜自拍 | 鲨鱼夹盘发
        {
            "id": 5,
            "slug": "05_dorm_mirror_phone_selfie_clawclip",
            "type": "selfie",
            "title": "宿舍穿衣镜前举手机对镜自拍卖萌",
            "hairstyle": "韩系鲨鱼夹慵懒盘发+两侧碎发",
            "outfit_tag": "autumn_navy_cable_cardigan",
            "scene_tag": "dorm_mirror_selfie",
            "seconds": 7,
            "garment": AUTUMN / "06_taobao_秋装搭配一整套俏皮活泼小个子韩剧学院风针织开衫短裙两件套装女_虎窝淘_headless.jpg",
            "dressed_reuse": None,
            "ref_video": None,
            "caption": "出门前对镜检查一下今日秋装🪞 #对镜自拍 #鲨鱼夹 #女大学生穿搭",
            "bgm": "轻快俏皮韩系穿搭BGM",
            "prompt": (
                "image0: 【机位与方位】真实的宿舍落地穿衣镜对镜自拍视角（镜头透过微带生活痕迹的木框全身穿衣镜拍摄，呈胸上至大腿的半身七分构图），"
                "iPhone原相机室内日常柔和灯光直出质感，全程闭嘴不说话。"
                "【人物与发型服装】image0中的清秀中国女大学生（保持100%完全一致的五官长相、自然鹅蛋脸、清透淡妆），将黑发用一枚奶白色哑光鲨鱼夹随性盘在脑后，颈侧与额前垂落几缕温柔碎发；"
                "身穿image0中的藏青色麻花短款针织开衫、白色修身短打底与灰色A字短裙，右肩挎着黑色学院包。"
                "【场景方位细节】画面左缘隐约可见穿衣镜浅木色边框；镜面反射出真实整洁的中国大学女生宿舍一角：她身后左侧是白色上床下桌铁架与浅米色遮光床帘，右侧书桌上有台灯、水杯、化妆品收纳架和敞开一半的衣柜，头顶柔和的暖白吸顶灯光自然洒下，镜面光影真实无过度磨皮。"
                "【分段动作时序】0-2.5秒：她右手稳稳举着一部套着可爱透明小花手机壳的白色智能手机在胸口偏右位置对着镜子拍摄（手机完全不挡脸），身体微微向左侧转15度，眼神看着镜中屏幕满意地轻轻打量自己的穿搭；"
                "2.5-5.0秒：她左手自然轻提一下灰色短裙边角并轻轻晃了晃肩膀，同时微微歪头对着镜子俏皮地wink眨了一下右眼卖萌；"
                "5.0-7.0秒：她放下左手轻轻顺了一下耳侧碎发，对着镜中镜头露出乖巧甜甜的邻家微笑，手部握手机姿态与镜面透视完全自然准确无畸变。"
            ),
        },
        # 06 - DANCE (2085254849725251585): 经典红领结JK宿舍过道甜妹手势舞 | 元气高马尾
        {
            "id": 6,
            "slug": "06_dorm_aisle_jk_dance_ponytail",
            "type": "dance",
            "title": "经典红领结JK宿舍高马尾手势舞",
            "hairstyle": "青春高马尾+微卷鬓角碎发",
            "outfit_tag": "jk_classic_red_tie_heisi",
            "scene_tag": "dorm_aisle_warm_light",
            "frames": 216,
            "garment": JK / "10_1688_原创JK制服穿搭2026新款三本水手服上衣搭配同色百褶裙软妹套装女-阿里_headless.jpg",
            "dressed_reuse": None,
            "ref_video": DANCES / "04_BV1HTyZzfERQ_手势舞又来了.mp4",
            "caption": "红领结水手服配高马尾也太元气了吧✨ #jk制服 #高马尾 #手势舞",
            "bgm": "原视频节奏感甜妹手势舞热歌",
            "prompt": """subject_definitions:
r34l1sm，视频1为源手势舞动作参考视频，严格保留原视频中女孩的整套上身律动、手势节拍、轻晃肩膀与正面中近景构图；
<Subject 1> 是 < Picture 1 > 中展示的中国女大学生，五官长相、自然鹅蛋脸、清透淡妆与饱满匀称的身材比例与 < Picture 1 > 100%完全一致，发型改为利落青春的高马尾配自然垂落的微卷鬓角碎发，身穿 < Picture 1 > 中的经典白三本JK水手服、酒红色领结与深蓝色百褶短裙。

summary:
将视频1的主角、服装与背景完整替换为 <Subject 1> 穿着红领结水手服在中国大学女生宿舍温暖明亮的过道白墙前跳同一套手势舞，全程闭嘴不说话，画面绝不出现手机。

retention_analysis:
视频1：motion_reference，严格继承原视频主角的整套手势舞动作节奏、肩膀微律动与甜美神态；彻底移除原视频背景墙英文字母、原人物、灰色羽绒服和左上角水印。
< Picture 1 >：identity_and_outfit_reference，100%锁定人物面部一致性与白三本红领结JK水手服+深蓝百褶短裙细节，发型换为青春高马尾。

detailed_description:
【机位与方位】手机固定放在胸口略偏低高度平视正拍，人物居中呈腰部以上中近景构图，iPhone原相机室内日常柔和灯光直出质感。
【场景空间细节】真实的中国大学女生宿舍靠门内侧与过道空间：正后方是干净略带生活气息的浅米白墙面与宿舍木门一角，画面左侧可见上床下桌白色铁艺爬梯与浅灰色床帘边缘，画面右侧隐约露出书桌台灯与挂着帆布袋的挂钩，头顶偏暖白的宿舍顶灯柔和打亮她的脸庞与水手服白衣领。
【动作与表情】从0秒至9秒，她全程闭嘴不说话，眼神灵动直视镜头带着甜美俏皮的笑意，精准自然地复刻视频1的整套手势舞动作，高马尾与酒红领结随节奏轻快摆动，五指与衣领褶皱自然流畅无畸变。

overall_soundscape:
保留安静自然的室内底噪，同步原视频背景音乐与节拍。""",
        },
        # 07 - SELFIE (2086109153915162626): 校园秋日林荫道散步回眸自拍 | 半扎公主头蝴蝶结
        {
            "id": 7,
            "slug": "07_campus_boulevard_selfie_halfup",
            "type": "selfie",
            "title": "校园林荫道放学散步手持自拍回眸",
            "hairstyle": "温柔半扎公主头+奶白丝带蝴蝶结夹",
            "outfit_tag": "autumn_grey_cardigan_jk",
            "scene_tag": "campus_boulevard_students",
            "seconds": 7,
            "garment": None,
            "dressed_reuse": BATCH_V1 / "01_early_class" / "01_dressed.png",
            "ref_video": None,
            "caption": "下课走在这条银杏道上心情超治愈🌿 #校园日常 #半扎发 #女大学生",
            "bgm": "温柔校园下课治愈轻钢琴",
            "prompt": (
                "image0: 【机位与方位】第一人称手机前置摄像头手持跟随自拍（镜头位于人物正前方略偏左60厘米处，微仰约5度，伴随轻缓步伐产生自然微晃），"
                "iPhone原相机下午四点柔暖日光直出质感，全程闭嘴不说话，画面绝不出现手机。"
                "【人物与发型服装】image0中的清秀中国女大学生（保持100%完全一致的五官长相、自然鹅蛋脸、清透淡妆），将上半部分黑色长发温柔半扎成一个甜美公主头，脑后别着一枚浅奶白色丝带蝴蝶结发夹，下半部分柔顺长发自然披在双肩；"
                "身穿image0中的灰色学院白边V领针织开衫与同色百褶短裙。"
                "【场景方位与路人细节】她正走在下午下课时的中国大学校园林荫主干道人行砖道上：画面两侧是高大的秋日梧桐树与低矮路灯杆，地上散落着几片金黄落叶；画面左后方是虚化的红砖教学楼外墙，右后方是停着几辆共享单车的路边区域；"
                "身后约8-18米的林荫道上，自然有3-4位穿着日常卫衣外套、背着书包的模糊虚化大学生路人两两结伴迎面或同向慢慢走过，呈现极度真实的大学校园下课氛围；金黄色斜阳透过树叶从左后上方打在她的发丝上形成自然逆光发边。"
                "【分段动作时序】0-2.5秒：她边沿着林荫道轻快缓步前行边看向前方镜头，微风轻轻吹起肩头长发，她唇角含笑眼神清澈；"
                "2.5-5.0秒：她轻轻放慢脚步微微向左侧转头看了一眼飘落的树叶与身后校园风景，随即立刻转回正视镜头，右手自然抬起在嘴角旁轻轻比了个可爱的半心手势卖萌；"
                "5.0-7.0秒：她放下手抿嘴羞涩地弯眼浅笑，继续轻快向前走去，人物五官稳定、背景路人行走自然无穿帮。"
            ),
        },
        # 08 - DANCE (2085254849725251585): 薄荷绿JK宿舍书桌近景戳脸手势舞 | 侧编单麻花辫
        {
            "id": 8,
            "slug": "08_dorm_closeup_mint_jk_dance_sidebraid",
            "type": "dance",
            "title": "薄荷绿JK侧编麻花辫近景戳脸手势舞",
            "hairstyle": "温柔侧编单麻花辫搭左肩+空气刘海",
            "outfit_tag": "jk_mint_polkadot_sailor",
            "scene_tag": "dorm_desk_closeup",
            "frames": 216,
            "garment": JK / "19_taobao_抚蝶女子薄荷白巧jk制服套装水手服女正统日系学院风百褶裙jk裙_headless.jpg",
            "dressed_reuse": None,
            "ref_video": DANCES / "01_BV1D35G6WEpG_舌头吐早了#女大学生_#甜妹_#这个手势舞包甜的.mp4",
            "caption": "薄荷绿水手服+侧麻花辫也太乖了吧🍬 #甜妹手势舞 #jk制服 #女大学生",
            "bgm": "原视频甜系戳脸手势舞热歌",
            "prompt": """subject_definitions:
r34l1sm，视频1为源近景手势舞动作参考视频，严格保留原视频中女孩的手指戳脸、托腮、可爱手势节拍与近景特写构图；
<Subject 1> 是 < Picture 1 > 中展示的中国女大学生，五官长相、自然鹅蛋脸、清透淡妆与皮肤质感与 < Picture 1 > 100%完全一致，发型改为温柔乖巧的侧编单麻花辫自然垂在左肩胸前、额前配轻盈空气碎发，身穿 < Picture 1 > 中的薄荷绿奶白领边与波点蝴蝶结JK水手服。

summary:
将视频1的主角、黑色羽绒服与走廊背景完整替换为 <Subject 1> 穿着薄荷绿奶白波点JK水手服坐在宿舍书桌前近景前置自拍跳同一套戳脸手势舞，全程闭嘴不说话，画面绝不出现手机。

retention_analysis:
视频1：motion_reference，严格复刻原视频主角的戳脸、比手势节拍与俏皮灵动的眼神微表情；彻底移除原视频人物、黑色羽绒服与原走廊天花板背景。
< Picture 1 >：identity_and_outfit_reference，100%锁定人物面部五官一致性与薄荷绿水手服领口波点大蝴蝶结细节，发型切换为左肩侧编单麻花辫。

detailed_description:
【机位与方位】纯第一人称手机前置摄像头固定近景自拍视角（镜头平视略微低仰约5度，肩部以上近景大头特写构图），iPhone原相机室内柔和灯光真实直出，画面绝不出现任何手机。
【场景空间细节】真实温馨的中国大学女生宿舍上床下桌书桌前：人物正后方近处是浅木色书桌隔板与整齐码放的几本彩色课本，头后上方可见白色铁艺上铺床架与淡奶油色遮光床帘一角，柔和偏暖白的台灯从左前方轻柔打亮她的脸颊与薄荷绿水手服领口，背景景深自然微虚。
【动作与表情】从0秒至9秒，她全程闭嘴不说话，严格复刻视频1的可爱食指戳脸颊、嘟嘴与灵动眨眼等手势舞细节，手指纤细自然、五指无畸变，左肩侧编麻花辫随头部俏皮歪动轻轻摆动。

overall_soundscape:
保留安静自然的室内底噪，同步原视频甜系手势舞背景音乐。""",
        },
        # 09 - SELFIE (2086109153915162626): 傍晚公园草坪长椅托腮卖萌自拍 | 慵懒低丸子头
        {
            "id": 9,
            "slug": "09_park_bench_sunset_selfie_lowbun",
            "type": "selfie",
            "title": "傍晚公园夕阳长椅托腮卖萌自拍",
            "hairstyle": "温柔慵懒低丸子头+微卷龙须碎发",
            "outfit_tag": "autumn_blue_grey_knit",
            "scene_tag": "park_sunset_bench_passersby",
            "seconds": 7,
            "garment": AUTUMN / "15_taobao_2026秋冬装一整套巨好看的甜美温柔学院风针织开衫超好看冬裙套装_headless.jpg",
            "dressed_reuse": None,
            "ref_video": None,
            "caption": "傍晚在公园吹风发呆，夕阳好温柔呀🌇 #公园自拍 #低丸子头 #卖萌",
            "bgm": "傍晚落日温柔治愈R&B纯音乐",
            "prompt": (
                "image0: 【机位与方位】手机固定架在公园长椅旁的桌面/低处斜前方微微平视近景自拍视角（镜头在人物正前方略偏右65厘米处，胸上至腰部半身近景），"
                "iPhone原相机傍晚黄金时刻暖光直出质感，带一丝自然的柔光朦胧感，全程闭嘴不说话，画面绝不出现手机。"
                "【人物与发型服装】image0中的清秀中国女大学生（100%锁定完全一致的五官长相、自然鹅蛋脸、清透淡妆），黑发在脑后低低盘成一个松散温柔的低丸子头，脸颊两侧垂着微卷龙须碎发；"
                "身穿image0中的灰蓝色软糯提花针织开衫、系着同色系浅蓝软围巾，下搭雾霾蓝短裙。"
                "【场景方位与路人细节】她舒适地坐在城市公园大草坪边缘的深棕色木质靠背长椅上：画面左后方是沐浴在橘粉色夕阳下的开阔绿色草坪与几棵高大秋树；"
                "画面右后方是蜿蜒的公园沥青步道，步道与草坪远处约12-20米处自然有2-3位模糊虚化的散步市民与一位牵着小狗慢走的女孩经过，生活气息极其真实；"
                "下午五点温暖低斜的金色夕阳光从画面左侧透射过来，照亮她的脸侧轮廓与围巾绒毛质感。"
                "【分段动作时序】0-2.5秒：她身体微微前倾，双手轻轻托住下巴做捧花卖萌姿势，眼眸亮晶晶地看着镜头温柔微笑；"
                "2.5-5.0秒：她调皮地把头先向左轻歪一下、再向右轻歪一下，伴随一次俏皮的单眼眨眼和轻微嘟嘴卖萌，龙须碎发随夕阳微风轻飘；"
                "5.0-7.0秒：她忍不住抿嘴笑出浅浅酒窝，放下右手轻轻理了理颈间的蓝色软围巾，安静温柔地望着镜头，全程真实自然无畸变。"
            ),
        },
        # 10 - DANCE (2085254849725251585): 冬季学院JK校园安静广场小彤摇手势舞 | 温柔微卷披发
        {
            "id": 10,
            "slug": "10_campus_square_jk_dance_wavy",
            "type": "dance",
            "title": "校园傍晚广场冬季JK微卷发俏皮手势舞",
            "hairstyle": "温柔自然黑茶微卷长披发",
            "outfit_tag": "winter_jk_cozy_knit",
            "scene_tag": "campus_square_sunset_passersby",
            "frames": 216,
            "garment": None,
            "dressed_reuse": ROOT / "data" / "outputs" / "winter_jk_h3_selfie_10s" / "01_dressed.png",
            "ref_video": DANCES / "07_BV1ssLoz4Ek2_超可爱的手势舞！耶比耶比耶✌🏻小彤摇～巨简单快来学.mp4",
            "caption": "傍晚下课在教学楼前偷偷摇一个✌🏻 #耶比耶比耶 #jk穿搭 #女大学生",
            "bgm": "原视频耶比耶比耶小彤摇轻快热歌",
            "prompt": """subject_definitions:
r34l1sm，视频1为源手势舞动作参考视频，严格保留原视频中女孩的“耶比耶比耶”俏皮手势舞双手节拍、轻快左右摇摆律动与正面七分中景构图；
<Subject 1> 是 < Picture 1 > 中展示的中国女大学生，五官长相、自然鹅蛋脸、清透淡妆与身材比例与 < Picture 1 > 100%完全一致，发型为蓬松温柔的自然黑茶微卷长披发自然垂落双肩，完整身穿 < Picture 1 > 中的冬季深色学院风JK针织开衫制服套装、格子短裙与黑丝。

summary:
将视频1的主角、服装与背景完整替换为 <Subject 1> 站在傍晚柔和夕阳下的中国大学教学楼前石板空地跳同一套“耶比耶比耶”俏皮手势舞，远景自然有2-3位放学走过的模糊同学，真实手机固定低腰微仰视角，全程闭嘴不说话。

retention_analysis:
视频1：motion_reference，严格复刻原视频主角的双手比耶摆动、肩膀轻摇与开心表情时序；彻底移除原视频背景、原人物、原服装与水印。
< Picture 1 >：identity_and_outfit_reference，100%锁定面部五官一致性与冬季学院风JK开衫+格裙黑丝整套穿搭细节，长发呈自然微卷质感。

detailed_description:
【机位与方位】手机固定放在腰部高度微微仰拍约6度，人物居中呈七分中景构图，iPhone后置原相机傍晚柔光真实直出质感，画面绝不出现手机。
【场景方位与路人细节】傍晚五点左右的中国大学教学楼外开阔浅灰地砖广场一侧：正后方约15米处是柔和虚化的浅色现代大学教学楼玻璃窗与台阶，画面左侧是几棵秋末微黄的校园行道树与路灯，画面右侧是通往宿舍区的步道；远处教学楼台阶与右侧步道上自然有2-3位背着书包、景深虚化的大学生同学慢慢走过，呈现真实的傍晚校园烟火气；温暖柔和的傍晚落日余晖从左上方斜照下来，勾勒出她的微卷发丝与柔和轮廓。
【动作与表情】从0秒至9秒，她全程闭嘴不说话，面带青春开朗的甜美笑容看着镜头，精准流畅地复刻视频1的双手比耶与轻快摇摆手势舞动作，微卷长发与格子裙摆随节拍轻柔摆动，五指清晰准确无畸变。

overall_soundscape:
保留微弱真实的傍晚校园微风环境底噪，同步原视频轻快节奏背景音乐。""",
        },
    ]


def build_2085_video_edit_nodes(video_url: str, image_url: str, prompt: str, frames: int = 216) -> list[dict[str, str]]:
    """2085254849725251585: Hailuo H3 (High Adherence) Video Editing with 4-step realism LoRA."""
    return [
        {"nodeId": "68", "fieldName": "video", "fieldValue": video_url},
        {"nodeId": "68", "fieldName": "frame_load_cap", "fieldValue": str(int(frames))},
        {"nodeId": "46", "fieldName": "value", "fieldValue": "1024"},
        {"nodeId": "59", "fieldName": "value", "fieldValue": prompt},
        {"nodeId": "327", "fieldName": "lora_name", "fieldValue": "dmad_minimax_h3_4step_full_critic_comfyui_real.safetensors"},
        {"nodeId": "327", "fieldName": "strength_model", "fieldValue": "1"},
        {"nodeId": "60", "fieldName": "image", "fieldValue": image_url},
    ]


def write_publish_guide(slate: list[dict[str, Any]], results: list[dict[str, Any]], out_path: Path) -> None:
    res_map = {r["id"]: r for r in results}
    lines = [
        "# 女大学生 10 条精选视频（5 舞蹈 + 5 公园/镜前真实自拍 · 多样发型 · AI 率质检）交付表\n",
        "| # | 类型 | 主题 | 发型 | 工作流 | 真实度 | AI率 | 人脸相似度 | 成品路径 | 小红书/抖音去AI文案 | 积分 |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for item in slate:
        r = res_map.get(item["id"], {})
        vid = r.get("video_path", "(待生成)")
        app = "2085254849725251585" if item["type"] == "dance" else "2086109153915162626"
        pts = f"{r.get('total_points', 0):.2f}" if r else "-"
        ra = r.get("realism_audit") or {}
        r_score = f"{ra['realism_score']:.1f}" if "realism_score" in ra else "-"
        ai_p = f"{ra['ai_probability']*100:.1f}%" if ra.get("ai_probability") is not None else "-"
        f_sim = f"{ra['face_similarity_avg']:.3f}" if ra.get("face_similarity_avg") is not None else "-"
        xhs = PromptCompiler.generate_social_copy(
            item["title"], item.get("hairstyle", ""), item.get("outfit_tag", ""), item.get("scene_tag", ""), "xiaohongshu"
        )["title"]
        lines.append(
            f"| {item['id']:02d} | `{item['type']}` | {item['title']} | {item['hairstyle']} | `{app}` "
            f"| {r_score} | {ai_p} | {f_sim} | `{vid}` | {xhs} / {item['caption']} | {pts} |"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description="女大学生 10 条视频 V2（5舞蹈2085 + 5真实自拍2086，多样发型+自然路人+AI率质检重做）")
    p.add_argument("--only", type=int, nargs="*", default=None, help="只跑指定编号（如 --only 1 2）")
    p.add_argument("--dry-run", action="store_true", help="仅校验全部路径与节点参数，不发起云端任务")
    p.add_argument("--realism-gate", action="store_true", help="启用4层AI率/人脸一致性自动质检与不达标自动重做")
    p.add_argument("--max-ai-prob", type=float, default=0.55)
    p.add_argument("--min-face-sim", type=float, default=0.36)
    p.add_argument("--max-realism-retries", type=int, default=2)
    p.add_argument("--max-item-points", type=float, default=180.0)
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
    dance_cnt = sum(1 for x in slate if x["type"] == "dance")
    selfie_cnt = sum(1 for x in slate if x["type"] == "selfie")
    assert dance_cnt == 5 and selfie_cnt == 5, f"Expected 5/5 split, got {dance_cnt}/{selfie_cnt}"
    for item in selected:
        if item["dressed_reuse"]:
            if not Path(item["dressed_reuse"]).exists():
                errors.append(f"#{item['id']} missing dressed_reuse: {item['dressed_reuse']}")
        elif not item["garment"] or not Path(item["garment"]).exists():
            errors.append(f"#{item['id']} missing garment: {item['garment']}")
        if item["type"] == "dance":
            if not item["ref_video"] or not Path(item["ref_video"]).exists():
                errors.append(f"#{item['id']} missing ref_video: {item['ref_video']}")
            nodes = build_2085_video_edit_nodes("v.mp4", "i.png", item["prompt"], item["frames"])
            assert any(n["nodeId"] == "327" and n["fieldName"] == "strength_model" and n["fieldValue"] == "1" for n in nodes)
        else:
            nodes = WorkflowRunner.build_daily_i2v_nodes("i.png", item["prompt"], seconds=int(item["seconds"]))
            assert any(n["nodeId"] == "199" and n["fieldName"] == "strength_model" and n["fieldValue"] == "0" for n in nodes)

    if errors:
        for e in errors:
            print("[ERROR]", e, flush=True)
        sys.exit(1)

    if args.dry_run:
        write_publish_guide(slate, [], guide_path)
        print(f"[DRY-RUN OK] 10/10 校验通过（5 舞蹈[2085254849725251585] + 5 自拍[2086109153915162626]），全部服装/手势舞/节点参数合法。", flush=True)
        print(f"[DRY-RUN OK] 交付排期表已生成：{guide_path}", flush=True)
        return

    runner = WorkflowRunner()
    mem = MemoryStore()
    results: list[dict[str, Any]] = []
    if summary_path.exists():
        try:
            results = json.loads(summary_path.read_text(encoding="utf-8")).get("items", [])
        except Exception:
            results = []
    by_id = {r["id"]: r for r in results}

    log(f"=== 开始 V2 批量生产 {len(selected)} 条视频（5舞蹈 + 5自拍，多样发型+自然路人） -> {OUT_BASE} ===")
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

            log(f"\n--- [#{item['id']:02d}/10] [{item['type'].upper()}] {item['title']} | 发型: {item['hairstyle']} ---")
            try:
                # Step 1: Dress or reuse
                if item["dressed_reuse"]:
                    dressed_path = Path(item["dressed_reuse"])
                    log(f"  [Step 1] 复用定妆照：{dressed_path}")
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

                # Step 2: 2085254849725251585 (Dance) or 2086109153915162626 (Selfie) + Optional Realism Auto-Retry Gate
                d_up = runner.upload(client, dressed_path)
                active_prompt, _ = PromptCompiler.sanitize(item["prompt"])
                model_key = "hailuo_video_edit" if item["type"] == "dance" else "hailuo_i2v"
                max_gate_rounds = (args.max_realism_retries + 1) if args.realism_gate else 1
                best_audit: dict[str, Any] = {}
                best_score = -1.0
                best_mp4 = final_mp4

                for gate_round in range(1, max_gate_rounds + 1):
                    if gate_round > 1 and item_pts >= args.max_item_points:
                        log(f"  [BUDGET CAP] 已消耗 {item_pts:.2f} pts >= 上限 {args.max_item_points} pts，停止自动重试")
                        break
                    round_mp4 = final_mp4 if gate_round == 1 else (vid_dir / f"retry_{gate_round}.mp4")
                    r2: dict[str, Any] = {}
                    for attempt in range(1, 4):
                        try:
                            if item["type"] == "dance":
                                v_up = runner.upload(client, Path(item["ref_video"]))
                                nodes = build_2085_video_edit_nodes(v_up, d_up, active_prompt, item["frames"])
                                app_id = "2085254849725251585"
                            else:
                                nodes = runner.build_daily_i2v_nodes(d_up, active_prompt, seconds=int(item["seconds"]), optimize_prompt=False)
                                app_id = "2086109153915162626"
                            step2_tid = runner.submit(client, app_id, nodes)
                            log(f"  [Step 2 r{gate_round} try {attempt}] 提交 {app_id} taskId={step2_tid}")
                            r2 = runner.poll_and_download(client, step2_tid, round_mp4)
                            break
                        except Exception as err:
                            log(f"  [WARN r{gate_round} try {attempt}] {err}")
                            if attempt == 3:
                                raise
                            time.sleep(5)

                    p2 = float(r2.get("charged_points") or 0)
                    item_pts += p2
                    ra = audit_realism(
                        round_mp4,
                        anchor_path=ANCHOR,
                        max_ai_prob=args.max_ai_prob,
                        min_face_sim=args.min_face_sim,
                    )
                    log(
                        f"  [Realism r{gate_round}] score={ra.get('realism_score')} ai={ra.get('ai_probability')} "
                        f"face={ra.get('face_similarity_avg')} verdict={ra.get('verdict')} ({p2:.2f} pts)"
                    )
                    if float(ra.get("realism_score") or 0.0) > best_score:
                        best_score = float(ra.get("realism_score") or 0.0)
                        best_audit = ra
                        best_mp4 = round_mp4
                    if not args.realism_gate or ra.get("passed"):
                        break
                    active_prompt = PromptCompiler.mutate_for_retry(
                        active_prompt, model=model_key, failure_reasons=ra.get("failure_reasons") or [], attempt=gate_round
                    )
                    log(f"  [AUTO-RETRY] 未达真实度阈值({ra.get('failure_reasons')})，已改写提示词进入第 {gate_round + 1} 轮")

                if best_mp4 != final_mp4 and best_mp4.is_file():
                    final_mp4.write_bytes(best_mp4.read_bytes())

                qc = audit_dance_video(final_mp4, min_duration=4.0, max_duration=20.0, require_vertical=True, use_ollama=False)
                log(f"  [Step 2] 完成：{final_mp4} (累计 {item_pts:.2f} pts) | QC dur={qc.get('duration')}s face={qc.get('single_face_ratio')}")

                mem.record_publish({
                    "route": "dance" if item["type"] == "dance" else "daily_i2v",
                    "topic": item["title"],
                    "outfit_tag": item["outfit_tag"],
                    "scene_tag": item["scene_tag"],
                    "reference_video": str(item["ref_video"]) if item["ref_video"] else "",
                    "output_path": str(final_mp4),
                    "charged_points": round(item_pts, 2),
                    "task_ids": [t for t in (step1_tid, step2_tid) if t],
                    "notes": f"{item['hairstyle']} | {item['caption']}",
                })
                rec = {
                    "id": item["id"],
                    "slug": item["slug"],
                    "type": item["type"],
                    "title": item["title"],
                    "hairstyle": item["hairstyle"],
                    "status": "SUCCESS",
                    "dressed_path": str(dressed_path),
                    "video_path": str(final_mp4),
                    "step1_taskId": step1_tid,
                    "step2_taskId": step2_tid,
                    "total_points": round(item_pts, 2),
                    "caption": item["caption"],
                    "bgm": item["bgm"],
                    "qc": qc,
                    "realism_audit": best_audit,
                }
                (vid_dir / "result.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
                by_id[item["id"]] = rec
            except Exception as e:
                log(f"  [FAIL #{item['id']:02d}] {e}")
                by_id[item["id"]] = {
                    "id": item["id"],
                    "slug": item["slug"],
                    "type": item["type"],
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

    log(f"\n=== V2 BATCH FINISHED: {ok_cnt}/{len(slate)} 成功，总消耗 {total_pts:.2f} pts ===")


if __name__ == "__main__":
    main()
