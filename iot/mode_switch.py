"""Dispatch requests to one of two isolated mode-specific applications."""
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Literal
from starlette.websockets import WebSocketDisconnect


class ModeChoice(BaseModel):
    mode: Literal['replay', 'simulation']


class ModeRouter:
    def __init__(self, apps, sources, states, brokers, initial='replay'):
        self.apps, self.sources, self.states, self.brokers = apps, sources, states, brokers
        self.active = initial
        self.generation = 0
        self.lock = asyncio.Lock()

    async def select(self, mode):
        if mode == self.active:
            return {'mode': mode, 'changed': False}
        old = self.active
        if self.states[old].get_session().status in ('running', 'calibrating'):
            raise HTTPException(409, 'Finish the active demo session before switching modes.')
        # Stop the old data source before switching; each mode retains its own DB.
        await asyncio.to_thread(self.sources[old].command, 'stop')
        await asyncio.to_thread(self.sources[mode].command, 'stop')
        await asyncio.to_thread(self.brokers[old].stop)
        try:
            await asyncio.to_thread(self.brokers[mode].start)
        except Exception:
            await asyncio.to_thread(self.brokers[old].start)
            raise
        self.active = mode
        self.generation += 1
        return {'mode': mode, 'changed': True}

    def build(self, lifespan=None):
        outer = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

        @outer.get('/api/mode')
        async def get_mode():
            return {'mode': self.active}

        @outer.post('/api/mode')
        async def set_mode(body: ModeChoice):
            async with self.lock:
                return await self.select(body.mode)

        outer.add_middleware(ModeDispatch, router=self)
        return outer


class ModeDispatch:
    def __init__(self, app, router):
        self.app, self.router = app, router

    async def __call__(self, scope, receive, send):
        r = self.router
        kind = scope['type']
        if kind not in ('http', 'websocket') or scope['path'] == '/api/mode':
            return await self.app(scope, receive, send)
        if kind == 'http':
            # Pin all HTTP operations, including session writes, to the selected app.
            async with r.lock:
                return await r.apps[r.active](scope, receive, send)
        generation = r.generation
        app = r.apps[r.active]
        closed = False

        async def mode_send(message):
            nonlocal closed
            if message['type'] == 'websocket.send' and generation != r.generation:
                if not closed:
                    closed = True
                    await send({'type': 'websocket.close', 'code': 1012})
                raise WebSocketDisconnect(1012)
            if not closed:
                await send(message)

        try:
            await app(scope, receive, mode_send)
        except WebSocketDisconnect:
            pass
