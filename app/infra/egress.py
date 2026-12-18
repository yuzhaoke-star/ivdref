"""
外部调用网关 —— 所有"数据出网"必须经过这里。

针对原系统 Q7 的两个问题：
    1. AI 分析会把合同、发票等敏感文件地址直接发给外部模型，且**无任何审批**；
    2. API Key 明文硬编码在源码里。

这里的做法：
    - 密钥只从环境变量读（见 app/config.py），代码里不出现任何密钥；
    - 每次外发都要先过审批，审批通过才真正发出去；
    - 每次外发都留痕（谁、什么时候、发了什么、为什么）。
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.config import settings


class EgressDenied(PermissionError):
    """外发被拒绝。"""


@dataclass
class EgressRequest:
    """一次外发请求。"""

    resource_type: str  # 资源类型，如 "qualification_file"
    resource_id: int
    payload_summary: str  # 摘要：发了什么内容（不记录完整敏感内容）
    purpose: str  # 用途说明
    requested_by: int
    approved_by: int | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class EgressLog:
    """外发留痕。"""

    request: EgressRequest
    allowed: bool
    detail: str


def request_egress(req: EgressRequest) -> EgressLog:
    """申请外发。未审批的一律拒绝。

    这是"默认拒绝"原则：不是"先放行再补审批"，而是"没审批就不许出"。
    """
    if not settings.llm_api_key:
        raise EgressDenied("未配置外部服务密钥，外发功能已禁用")

    if req.approved_by is None:
        raise EgressDenied(f"外发申请未审批：{req.resource_type}#{req.resource_id}")

    if len(req.purpose.strip()) < 5:
        raise EgressDenied("外发必须填写用途说明")

    return EgressLog(request=req, allowed=True, detail="已审批，允许外发")
