from fastapi import FastAPI

from app.api import router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Twiggy Genie API",
        version="0.1.0",
        description="User scoped restaurant, cart, and ordering API.",
    )
    app.include_router(router)

    @app.get("/health", tags=["system"])
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()

