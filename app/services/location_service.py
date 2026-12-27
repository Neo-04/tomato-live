from uuid import UUID

from fastapi import HTTPException

from app.config import settings

GEO_KEY = "riders:geo"


def update_location(cache, rider_id, point):
    if abs(point.lat) > 85.05112878:
        raise HTTPException(422, "Latitude outside Redis GEO range")
    with cache.pipeline() as pipe:
        pipe.geoadd(GEO_KEY, [point.lng, point.lat, str(rider_id)])
        pipe.set(f"online:{rider_id}", "1", ex=settings.rider_offline_seconds)
        pipe.execute()
    return {"online": True}


def nearest_online(cache, lat, lng):
    if abs(lat) > 85.05112878:
        return []
    members = cache.geosearch(
        GEO_KEY, longitude=lng, latitude=lat,
        radius=settings.dispatch_radius_km, unit="km", sort="ASC",
    )
    if not members:
        return []
    presence = cache.mget([f"online:{m}" for m in members])
    riders = []
    for member, online in zip(members, presence):
        if online:
            try:
                riders.append(str(UUID(member)))
            except ValueError:
                continue
    return riders
