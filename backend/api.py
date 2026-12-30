import asyncio
import os
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from agent.executor import Executor
from agent.llm import LLM
from agent.retrieval import Retriever
from agent.tools import Tools
from backend.config import ROOT, load_config
from backend.database import Database
from backend.api_data import router as data_router
from backend.api_tickets import router as ticket_router
from backend.api_actions import router as action_router
from backend.streaming import router as stream_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config()
    async with Database(config) as db:
        retriever = await asyncio.to_thread(Retriever, db, config)
        llm = LLM(config=config)
        try:
            tools = Tools(db, retriever, config)
            app.state.config = config
            app.state.db = db
            app.state.tools = tools
            app.state.executor = Executor(db, llm, tools, config)
            app.state.capacity = asyncio.Semaphore(config.api.max_concurrent_investigations)
            app.state.tasks = {}
            app.state.decisions = asyncio.Lock()
            yield
        finally:
            await asyncio.gather(*getattr(app.state, 'tasks', {}).values(), return_exceptions=True)
            await llm.close()

app = FastAPI(title='AI Support Resolution Service', lifespan=lifespan)
app.include_router(data_router, prefix='/api')
app.include_router(ticket_router, prefix='/api')
app.include_router(action_router, prefix='/api')
app.include_router(stream_router, prefix='/api')

@app.get('/health')
async def health(request: Request):
    try:
        await request.app.state.db.query('SELECT 1 AS ready', mode='one')
    except Exception:
        raise HTTPException(status_code=503, detail='Database unavailable') from None
    return {'status': 'ready', 'database': 'reachable', 'agent': 'initialized',
            'llm': 'configured', 'tools': len(request.app.state.tools.definitions)}


app.mount('/', StaticFiles(directory=ROOT / 'frontend', html=True), name='frontend')

def main():
    import uvicorn
    load_dotenv(ROOT / '.env')
    host = os.environ['API_HOST']
    if host != '127.0.0.1':
        raise ValueError('Demo API must bind to 127.0.0.1')
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=int(os.environ['API_PORT'])))
    asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)

if __name__ == '__main__':
    main()
