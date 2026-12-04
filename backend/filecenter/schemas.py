"""文件中心相关 Schema 定义 - Pydantic 版本。

"""
from typing import Optional
from pydantic import Field

from extensions.schemas import AbstractBaseSchema, BaseSchema


class FileSchema(BaseSchema):
    """文件内容 Schema 基类。"""
    
    uuid: Optional[str] = Field(None, description="文件唯一标识（UUID）")
    filename: str = Field(..., description="文件名")
    mime_type: Optional[str] = Field(None, description="MIME类型")
    size: Optional[int] = Field(None, description="文件大小（字节）")
    md5: Optional[str] = Field(None, description="文件MD5")
    storage_path: str = Field(..., description="存储路径")
    uploaded_by: Optional[str] = Field(None, description="上传者")
    owner_business_type: Optional[str] = Field(None, description="归属对象类型")
    owner_business_id: Optional[int] = Field(None, description="归属对象ID")
    usage_type: Optional[str] = Field(None, description="业务种类")


class FileListSchema(AbstractBaseSchema):
    """根据业务信息获取文件列表。"""
    
    business_id: int = Field(..., description="业务ID")
    business_type: str = Field(..., description="业务类型")
    usage_type: str = Field(..., description="使用类型")
    include_history: bool = Field(
        False, description="是否包含历史留存文件（归属对象已退场）"
    )