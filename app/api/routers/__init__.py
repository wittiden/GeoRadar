from fastapi import APIRouter

from app.api.routers import catalog, exports, measurements, meta, runs, snapshots, stations, uploads

api_router = APIRouter()
api_router.include_router(meta.router)
api_router.include_router(catalog.router)
api_router.include_router(runs.router)
api_router.include_router(stations.router)
api_router.include_router(measurements.router)
api_router.include_router(exports.router)
api_router.include_router(uploads.router)
api_router.include_router(snapshots.router)
