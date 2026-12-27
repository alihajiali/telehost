import uvicorn
from app.application import create_app
from app.config import Settings

app = create_app()

if __name__ == '__main__':
    settings = Settings()
    uvicorn.run(app, host=settings.host, port=settings.port)
