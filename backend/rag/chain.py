from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough
from rag.embedder import get_vector_store
from config import GROQ_API_KEY, LLM_MODEL


def ask(question: str, user_id: str) -> str:
    """Query with user isolation - only search user's documents."""
    store = get_vector_store()
    

    retriever = store.as_retriever(
        search_kwargs={
            "k": 5,
            "filter": {"user_id": user_id}
        }
    )
    
    llm = ChatGroq(
        model=LLM_MODEL,
        api_key=GROQ_API_KEY,
        temperature=0,
    )
    
    prompt = PromptTemplate.from_template("""You are a helpful study assistant.
Answer using ONLY the context below.
If not found, say "I couldn't find this in your notes."
Be concise and clear.

Context:
{context}

Question: {question}

Answer:""")
    
    chain = (
        {
            "context": retriever | (lambda docs: "\n\n".join(d.page_content for d in docs)),
            "question": RunnablePassthrough()
        }
        | prompt
        | llm
        | StrOutputParser()
    )
    
    return chain.invoke(question)
