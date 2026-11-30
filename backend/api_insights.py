"""Authenticated reporting API; mounted with the application's existing staff dependency."""
from __future__ import annotations

import csv
import io
import sqlite3
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator

from backend.services.client_analytics import get_insights

class OutcomeRequest(BaseModel):
    outcome: Literal['open', 'won', 'lost']
    revenue_dt: float | None = Field(default=None, ge=0, le=1e12, allow_inf_nan=False, strict=True)
    cost_dt: float | None = Field(default=None, ge=0, le=1e12, allow_inf_nan=False, strict=True)

    @model_validator(mode='after')
    def check_money(self):
        if self.outcome != 'won' and (self.revenue_dt is not None or self.cost_dt is not None):
            raise ValueError('Only authenticated won outcomes may record revenue or costs')
        return self

def csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')):
        return "'" + value
    return value

def insights_router(require_admin: Callable) -> APIRouter:
    router = APIRouter(prefix='/api/admin/analytics', dependencies=[Depends(require_admin)])

    @router.get('/summary')
    def summary(days: int = Query(default=30, ge=1, le=3650)):
        return get_insights().summary(days)

    @router.get('/clients')
    def clients(limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0, le=1000000)):
        return get_insights().clients(limit, offset)

    @router.get('/export.csv')
    def export(limit: int = Query(default=10000, ge=1, le=10000), offset: int = Query(default=0, ge=0)):
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        fields = ['client_id', 'created_at', 'updated_at', 'score', 'stage', 'outcome', 'governorate', 'sector', 'surface_m2', 'total_budget_dt', 'market', 'timeline_months', 'revenue_dt', 'cost_dt', 'profit_dt']
        writer.writerow(fields)
        for client in get_insights().clients(limit, offset)['items']:
            row = {**client['profile'], **client}
            writer.writerow([csv_cell(row.get(key, '')) for key in fields])
        return Response('\ufeff' + output.getvalue(), media_type='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename="client-opportunities.csv"', 'Cache-Control': 'no-store'})

    @router.get('/clients/{client_id}')
    def detail(client_id: str):
        result = get_insights().detail(client_id)
        if result is None:
            raise HTTPException(404, 'Client profile not found')
        return result

    @router.patch('/clients/{client_id}/outcome')
    def outcome(client_id: str, request: OutcomeRequest):
        result = get_insights().set_outcome(client_id, request.outcome, request.revenue_dt, request.cost_dt)
        if result is None:
            raise HTTPException(404, 'Client profile not found')
        return result

    @router.delete('/clients/{client_id}')
    def delete(client_id: str):
        if not get_insights().delete(client_id):
            raise HTTPException(404, 'Client profile not found')
        return {'deleted': True}

    return router
