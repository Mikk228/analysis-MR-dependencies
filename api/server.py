from fastapi import FastAPI

from api.routes import router


app = FastAPI(title="MR Guard")
app.include_router(router)
