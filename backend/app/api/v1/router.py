"""Version 1 API router aggregation."""

from fastapi import APIRouter

from app.api.v1 import agents, editor, gpu, model_cache, models, projects, runtime, scripts, system, thumbnails, visual, voice, workflows, youtube

v1_router = APIRouter()
v1_router.include_router(system.router)
v1_router.include_router(runtime.router)
v1_router.include_router(projects.router)
v1_router.include_router(models.router)
v1_router.include_router(gpu.router)
v1_router.include_router(model_cache.router)
v1_router.include_router(agents.router)
v1_router.include_router(scripts.router)
v1_router.include_router(voice.router)
v1_router.include_router(visual.router)
v1_router.include_router(editor.router)
v1_router.include_router(thumbnails.router)
v1_router.include_router(youtube.router)
v1_router.include_router(workflows.router)
