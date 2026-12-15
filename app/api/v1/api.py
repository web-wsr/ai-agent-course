## 聚合路由

from fastapi import APIRouter, Depends

from app.api.v1.agents import router as agents_router
from app.api.v1.chat import router as chat_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.documents import router as documents_router
from app.api.v1.health import router as health_router
from app.api.v1.langchain_agent_rag import router as langchain_agent_rag_router
from app.api.v1.langchain_agents import router as langchain_agents_router
from app.api.v1.langchain_rag import router as langchain_rag_router
from app.api.v1.langchain_structured_outputs import (
    router as langchain_structured_outputs_router,
)
from app.api.v1.langchain_tools import router as langchain_tools_router
from app.api.v1.models import router as models_router
from app.api.v1.prompts import router as prompts_router
from app.api.v1.rag import router as rag_router
from app.api.v1.structured_outputs import router as structured_outputs_router
from app.api.v1.tool_calling import router as tool_calling_router
from app.api.v1.tools import router as tools_router
from app.core.constants import ApiTag
from app.dependencies.auth import verify_api_key

api_router = APIRouter()


api_router.include_router(health_router, tags=[ApiTag.HEALTH])
api_router.include_router(prompts_router, tags=["Prompts"])
api_router.include_router(
    agents_router, tags=[ApiTag.AGENTS], dependencies=[Depends(verify_api_key)]
)
api_router.include_router(models_router, tags=[ApiTag.MODELS])
api_router.include_router(
    chat_router, tags=[ApiTag.CHAT], dependencies=[Depends(verify_api_key)]
)
api_router.include_router(
    conversations_router,
    tags=[ApiTag.CONVERSATIONS],
    dependencies=[Depends(verify_api_key)],
)
api_router.include_router(
    rag_router, tags=[ApiTag.RAG], dependencies=[Depends(verify_api_key)]
)

api_router.include_router(
    tools_router, tags=[ApiTag.TOOLS], dependencies=[Depends(verify_api_key)]
)

api_router.include_router(
    documents_router,
    tags=[ApiTag.DOCUMENTS],
    dependencies=[Depends(verify_api_key)],
)

api_router.include_router(
    structured_outputs_router,
    tags=["Structured Outputs"],
    dependencies=[Depends(verify_api_key)],
)
api_router.include_router(
    tool_calling_router,
    tags=["Tool Calling"],
    dependencies=[Depends(verify_api_key)],
)

api_router.include_router(
    langchain_structured_outputs_router,
    tags=["LangChain Structured Outputs"],
)

api_router.include_router(
    langchain_tools_router,
    tags=["LangChain Tools"],
    dependencies=[Depends(verify_api_key)],
)

api_router.include_router(
    langchain_agents_router,
    tags=["LangChain Agents"],
    dependencies=[Depends(verify_api_key)],
)

api_router.include_router(
    langchain_rag_router,
    tags=["LangChain RAG"],
    dependencies=[Depends(verify_api_key)],
)

api_router.include_router(
    langchain_agent_rag_router,
    tags=["LangChain Agent RAG"],
    dependencies=[Depends(verify_api_key)],
)
