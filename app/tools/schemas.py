from typing import Literal

from pydantic import BaseModel, Field


class QueryOrderArgs(BaseModel):
    order_id: str = Field(
        ...,
        min_length=1,
        description="订单号，例如 10001",
    )


class QueryOrderResult(BaseModel):
    order_id: str = Field(..., description="订单号")
    status: Literal[
        "pending",
        "paid",
        "shipped",
        "delivered",
        "cancelled",
        "refunding",
        "refunded",
        "not_found",
    ] = Field(..., description="订单状态")

    status_text: str = Field(..., description="订单状态中文说明")

    tracking_company: str | None = Field(
        default=None,
        description="物流公司",
    )

    tracking_no: str | None = Field(
        default=None,
        description="物流单号",
    )

    latest_event: str | None = Field(
        default=None,
        description="最新物流节点",
    )


class QueryLogisticsArgs(BaseModel):
    tracking_no: str = Field(
        ...,
        min_length=1,
        description="物流单号",
    )


class QueryLogisticsResult(BaseModel):
    tracking_no: str = Field(..., description="物流单号")
    tracking_company: str = Field(..., description="物流公司")
    latest_event: str = Field(..., description="最新物流节点")

    status: Literal[
        "in_transit",
        "delivered",
        "exception",
        "not_found",
    ] = Field(..., description="物流状态")


class TransferHumanArgs(BaseModel):
    reason: str = Field(
        ...,
        min_length=1,
        description="转人工原因",
    )


class TransferHumanResult(BaseModel):
    ticket_id: str = Field(..., description="人工客服工单 ID")
    status: Literal["created"] = Field(default="created")
    message: str = Field(..., description="提示信息")


class SearchKnowledgeBaseArgs(BaseModel):
    query: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="检索问题或关键词，例如 公司年假有几天",
    )
    knowledge_base_id: str = Field(
        default="kb_company",
        description="知识库 ID，公司制度类问题默认 kb_company",
    )
    top_k: int = Field(
        default=3,
        ge=1,
        le=10,
        description="返回的文档片段数量",
    )


class KnowledgeBaseHit(BaseModel):
    document_id: str = Field(..., description="文档 ID")
    title: str = Field(..., description="文档标题")
    content: str = Field(..., description="命中的文档片段")
    score: float = Field(..., ge=0, description="相关度分数")


class SearchKnowledgeBaseResult(BaseModel):
    query: str = Field(..., description="实际检索的问题")
    knowledge_base_id: str = Field(..., description="知识库 ID")
    results: list[KnowledgeBaseHit] = Field(
        default_factory=list,
        description="命中的文档片段，按相关度倒序",
    )
    total: int = Field(default=0, ge=0, description="命中数量")
