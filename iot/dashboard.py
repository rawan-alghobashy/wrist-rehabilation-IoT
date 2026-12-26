from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse


def mount_dashboard(app, directory=None):
    root = Path(directory) if directory is not None else Path(__file__).resolve().parents[1] / 'web'
    app.mount('/dashboard/assets', StaticFiles(directory=root), name='dashboard-assets')

    @app.get('/dashboard', include_in_schema=False)
    def dashboard():
        return FileResponse(root / 'index.html')

    return app
