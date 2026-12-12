from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, field_validator
from .core import now

class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: int = 1
    appearance: str = Field('固定原创成年女大学生，亚洲甜美可爱清纯面孔，自然淡妆，真实皮肤纹理与发丝细节，身高160cm娇小匀称比例，D罩杯自然丰满身材，严格保持同一人物脸型与五官一致性，无AI塑料感。',max_length=2000)
    wardrobe: str = Field('青春甜美校园与日常穿搭：修身针织衫、百褶短裙、连衣裙、白丝或黑丝，自然贴合身材，无穿帮。',max_length=2000)
    framing: str = Field('角色母版图单人全身或七分身、头顶到双脚完整、自然日常窗光、手机或微单真实直出摄影质感；舞蹈参考视频单人正面平视、不挡脸、景别与机位高度匹配。',max_length=2000)
    dance_keyword: str = Field('美女单人热舞',min_length=1,max_length=120)
    fashion_keywords: list[str] = Field(default_factory=lambda:['女大学生 甜美 穿搭','纯欲 针织 短裙 穿搭'],max_length=6)

class Binding(BaseModel):
    model_config = ConfigDict(extra='forbid')
    app_id: str
    fields: dict[str,str] = Field(default_factory=dict)
    defaults: dict[str,str|int|float|bool] = Field(default_factory=dict)
    schema_hash: str = ''

class ProductionSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    image: Binding = Field(default_factory=lambda:Binding(
        app_id='2065651452301078528',
        fields={'positive':'12:text'},
        defaults={'111:value':'false','37:width':'1080','37:height':'1920','37:batch_size':'1','94:strength_model':'1.15'},
    ))
    dress: Binding = Field(default_factory=lambda:Binding(
        app_id='2012848202482978818',
        fields={'character':'107:image','clothing':'285:image'},
        defaults={'223:value':'让图一的人物穿上图二的衣服，保持人物五官、身材比例与自然真实光影完全一致'},
    ))
    motion: Binding = Field(default_factory=lambda:Binding(
        app_id='2076539122554019842',
        fields={'character':'1031:image','video':'1055:video'},
        defaults={'1048:value':'30','1049:value':'720','1050:value':'1280','1063:value':'301','1072:value':'0.35'},
    ))
    ds_input_per_million: float = Field(.3,gt=0,le=1000)
    ds_output_per_million: float = Field(1.2,gt=0,le=1000)
    ds_price_checked: str = '2026-11-25'
    ds_price_source: str = 'https://api-docs.deepseek.com/quick_start/pricing/'
    mcp_enabled: bool = False
    mcp_max_count: int = Field(1,ge=1,le=20)
    mcp_ds_budget: float = Field(0,ge=0,le=10000)
    mcp_rh_budget: float = Field(0,ge=0,le=100000)
    mcp_rh_unit: Literal['RH币','USD','CNY'] = 'RH币'

    @field_validator('ds_price_checked')
    @classmethod
    def valid_date(cls,value):
        from datetime import date
        checked=date.fromisoformat(value)
        if checked>date.today():raise ValueError('核对日期不能在未来')
        return value

class ProductionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: str = Field(min_length=1,max_length=120)
    account: str = 'default'
    count: int = Field(1,ge=1,le=20)
    ds_budget: float = Field(0,ge=0,le=10000)
    rh_budget: float = Field(0,ge=0,le=100000)
    rh_unit: Literal['RH币','USD','CNY'] = 'RH币'
    character_asset: str = ''
    reference_asset: str = ''
    clothing_asset: str = ''
    duration: int = Field(12,ge=8,le=20)
    notes: str = Field('',max_length=3000)
    runninghub_only: bool = False

def preferences(db): return Preferences.model_validate(db.get('production_preferences',{}))
def settings(db): return ProductionSettings.model_validate(db.get('production_settings',{}))
