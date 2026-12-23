"""Local Mission Control feature form with optimistic concurrency."""

from fastapi import Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ayllu_core.coordination.goals import add_feature, invalidate, log, required_text


class Feature(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=400)
    owner: str = "team"
    issue: str = Field(default="", max_length=120)
    key: str = ""
    epoch: str = ""


def install_features(app, store, port):
    @app.post("/goal/feature")
    def feature(
        payload: Feature,
        origin: str = Header(default=""),
        x_ayllu: str = Header(default=""),
    ):
        if (
            origin
            not in {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1")}
            or x_ayllu != "goal"
        ):
            raise HTTPException(403, "Local Mission Control only")
        try:
            with store.transaction() as g:
                if payload.epoch and payload.epoch != g["round"]:
                    raise ValueError("Mission changed. Refresh before saving.")
                if payload.key:
                    item = g["items"].get(payload.key)
                    if (
                        not payload.epoch
                        or not item
                        or item.get("kind") != "feature"
                        or item.get("source")
                        or item.get("work")
                        or item.get("resolution")
                    ):
                        raise ValueError("Only unclaimed local features can be edited")
                    if payload.owner not in (
                        "codex",
                        "claude",
                        "gemini",
                        "team",
                        "all",
                    ):
                        raise ValueError("Unknown owner")
                    item.update(
                        text=required_text(payload.text, 400),
                        owner=payload.owner,
                        issue=payload.issue.strip(),
                    )
                    invalidate(g)
                    key = payload.key
                    log(g, "chair", "feature_updated", key, "Edited in Mission Control")
                else:
                    key = add_feature(
                        g,
                        "chair",
                        payload.text,
                        owner=payload.owner,
                        issue=payload.issue,
                    )
                return {"item": key}
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
