"""公司知识库检索工具（mock 实现）。

真实项目里这里应该接向量检索 / ES，当前用本地 mock 文档 + 关键词打分，
保证离线可跑、结果可预期：问「公司年假有几天」时命中年假制度文档。
"""

import re

from app.tools.schemas import (
    KnowledgeBaseHit,
    SearchKnowledgeBaseResult,
)

KB_COMPANY = "kb_company"

# 忽略标点，只保留中文、字母、数字
_NOISE_PATTERN = re.compile(r"[^\w\u4e00-\u9fff]+")
_ASCII_TOKEN_PATTERN = re.compile(r"[a-z0-9]{2,}")

# 「规定 / 制度 / 流程」这类泛词几乎每个文档都有，留着只会污染排序
_GENERIC_TOKENS = {
    "规定",
    "制度",
    "流程",
    "如何",
    "怎么",
    "什么",
    "多少",
    "请问",
    "一下",
    "可以",
    "需要",
    "几天",
}

# 低于该分数视为无关，直接不返回，避免把不相干文档塞给模型
MIN_SCORE = 3.0


MOCK_KNOWLEDGE_DOCUMENTS = [
    {
        "knowledge_base_id": KB_COMPANY,
        "document_id": "doc_hr_001",
        "title": "员工年假制度",
        "content": (
            "员工入职满 1 年可享受 5 天带薪年假，满 3 年 10 天，满 5 年 15 天。"
            "年假需提前 3 个工作日在 OA 系统提交申请，经直属主管审批后生效；"
            "当年未休完的年假最多可结转 5 天至次年 3 月 31 日。"
        ),
    },
    {
        "knowledge_base_id": KB_COMPANY,
        "document_id": "doc_hr_002",
        "title": "病假与事假规定",
        "content": (
            "病假需提供二级以上医院出具的病假证明，事假按日扣减当日薪资。"
            "连续请假超过 3 天需部门负责人审批。"
        ),
    },
    {
        "knowledge_base_id": KB_COMPANY,
        "document_id": "doc_hr_003",
        "title": "加班与调休规则",
        "content": (
            "工作日加班可按 1:1 折算调休，法定节假日加班按 1:3 折算。"
            "调休需在加班发生后 3 个月内使用，逾期作废。"
        ),
    },
    {
        "knowledge_base_id": KB_COMPANY,
        "document_id": "doc_it_001",
        "title": "VPN 与远程办公网络",
        "content": (
            "远程办公需先在 IT 服务台提交 VPN 账号申请，审批通过后 1 个工作日内开通，"
            "账号不得转借他人使用。"
        ),
    },
    {
        "knowledge_base_id": KB_COMPANY,
        "document_id": "doc_fin_001",
        "title": "差旅报销流程",
        "content": (
            "差旅费用需在出差结束后 15 天内提交报销单，附发票与行程单，"
            "单笔超过 5000 元需财务总监审批。"
        ),
    },
]


def _query_tokens(query: str) -> set[str]:
    """把中文问题切成 2 字片段，英文/数字按整词切。"""

    text = _NOISE_PATTERN.sub("", query.lower())

    tokens = {
        text[index : index + 2]
        for index in range(len(text) - 1)
    }

    tokens.update(_ASCII_TOKEN_PATTERN.findall(query.lower()))

    return {token for token in tokens if token and token not in _GENERIC_TOKENS}


def _score(query: str, title: str, content: str) -> float:
    query_lower = query.lower()
    title_lower = title.lower()
    content_lower = content.lower()

    score = 0.0

    # 整句命中直接加分，避免长问题被切片后权重摊薄
    if len(query_lower) >= 2 and query_lower in content_lower:
        score += 8

    for token in _query_tokens(query):
        if token in title_lower:
            score += 5
        elif token in content_lower:
            score += 1 + content_lower.count(token) * 0.5

    return round(score, 2)


async def search_knowledge_base(
    query: str,
    knowledge_base_id: str = KB_COMPANY,
    top_k: int = 3,
) -> SearchKnowledgeBaseResult:
    scored_documents = []

    for document in MOCK_KNOWLEDGE_DOCUMENTS:
        if document["knowledge_base_id"] != knowledge_base_id:
            continue

        score = _score(query, document["title"], document["content"])

        if score < MIN_SCORE:
            continue

        scored_documents.append(
            {
                "document_id": document["document_id"],
                "title": document["title"],
                "content": document["content"],
                "score": score,
            }
        )

    scored_documents.sort(key=lambda item: (-item["score"], item["document_id"]))
    hits = [KnowledgeBaseHit(**item) for item in scored_documents[:top_k]]

    return SearchKnowledgeBaseResult(
        query=query,
        knowledge_base_id=knowledge_base_id,
        results=hits,
        total=len(hits),
    )
