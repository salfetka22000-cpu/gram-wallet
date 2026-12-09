import asyncio, os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
from . import db
from .bot import run_polling

@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()
    task=asyncio.create_task(run_polling())
    yield
    task.cancel()

app=FastAPI(title="GRAM Wallet", lifespan=lifespan)
app.mount("/static",StaticFiles(directory="app/static"),name="static")

@app.get("/")
async def home():
    return FileResponse("app/static/index.html")

@app.get("/health")
async def health():
    return {"ok": True, "service": "GRAM Wallet"}

if __name__=="__main__":
    uvicorn.run("app.main:app",host="0.0.0.0",port=int(os.getenv("PORT","8000")))
