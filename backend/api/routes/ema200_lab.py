"""routes/ema200_lab — EMA200 Lab research observer API (Phase 2/3)."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from backend.api import require_auth
from backend.ema200_lab import analytics

router = APIRouter()


@router.get("/api/ema200-lab/status")
def get_lab_status(
    symbol: str = Query("frxXAUUSD"),
    tf: str = Query("M5"),
    _auth=Depends(require_auth),
):
    return analytics.get_status(symbol=symbol, tf=tf)


@router.get("/api/ema200-lab/summary")
def get_lab_summary(
    tf: str | None = Query(None),
    session: str | None = Query(None),
    symbol: str | None = Query(None),
    start: str | None = Query(None),
    end: str | None = Query(None),
    include_duplicates: bool = Query(False),
    _auth=Depends(require_auth),
):
    return analytics.get_summary(
        tf=tf,
        session=session,
        symbol=symbol,
        start=start,
        end=end,
        include_duplicates=include_duplicates,
    )


@router.get("/api/ema200-lab/profiles")
def get_lab_profiles(
    tf: str | None = Query(None),
    event_type: str | None = Query("retest_hold_long"),
    session: str | None = Query(None),
    symbol: str | None = Query(None),
    start: str | None = Query(None),
    end: str | None = Query(None),
    period: str = Query("all"),
    include_duplicates: bool = Query(False),
    _auth=Depends(require_auth),
):
    return analytics.get_profiles(
        tf=tf,
        event_type=event_type,
        session=session,
        symbol=symbol,
        start=start,
        end=end,
        period=period,
        include_duplicates=include_duplicates,
    )


@router.get("/api/ema200-lab/events")
def get_lab_events(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    tf: str | None = Query(None),
    event_type: str | None = Query(None),
    session: str | None = Query(None),
    symbol: str | None = Query(None),
    start: str | None = Query(None),
    end: str | None = Query(None),
    status: str | None = Query(None),
    include_duplicates: bool = Query(False),
    _auth=Depends(require_auth),
):
    return analytics.list_events(
        tf=tf,
        event_type=event_type,
        session=session,
        symbol=symbol,
        start=start,
        end=end,
        status=status,
        include_duplicates=include_duplicates,
        limit=limit,
        offset=offset,
    )


@router.get("/api/ema200-lab/events/{event_id}")
def get_lab_event_detail(event_id: int, _auth=Depends(require_auth)):
    detail = analytics.get_event_detail(event_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="event not found")
    return detail


@router.get("/api/ema200-lab/horizons")
def get_lab_horizons(
    tf: str | None = Query(None),
    event_type: str | None = Query(None),
    session: str | None = Query(None),
    symbol: str | None = Query(None),
    start: str | None = Query(None),
    end: str | None = Query(None),
    period: str = Query("all"),
    include_duplicates: bool = Query(False),
    _auth=Depends(require_auth),
):
    return analytics.get_horizons(
        tf=tf,
        event_type=event_type,
        session=session,
        symbol=symbol,
        start=start,
        end=end,
        period=period,
        include_duplicates=include_duplicates,
    )


@router.get("/api/ema200-lab/export.csv")
def export_lab_csv(
    tf: str | None = Query(None),
    event_type: str | None = Query(None),
    session: str | None = Query(None),
    symbol: str | None = Query(None),
    start: str | None = Query(None),
    end: str | None = Query(None),
    include_duplicates: bool = Query(True),
    _auth=Depends(require_auth),
):
    body = analytics.export_csv(
        tf=tf,
        event_type=event_type,
        session=session,
        symbol=symbol,
        start=start,
        end=end,
        include_duplicates=include_duplicates,
    )
    fname = f"ema200_lab_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
