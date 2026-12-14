"""Publish or draft posts to X and Instagram via Buffer's 2026 GraphQL API."""

from __future__ import annotations

import os
from typing import Any

import requests

BUFFER_GRAPHQL_ENDPOINT = "https://api.buffer.com"


def _graphql(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    api_key = os.getenv("BUFFER_API_KEY", "").strip()
    if not api_key:
        raise ValueError("BUFFER_API_KEY is required.")
    resp = requests.post(
        BUFFER_GRAPHQL_ENDPOINT,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        json={"query": query, "variables": variables or {}},
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    if "errors" in payload:
        raise RuntimeError(f"Buffer GraphQL errors: {payload['errors']}")
    return payload["data"]


def list_channels() -> list[dict[str, Any]]:
    org_query = """
    query GetOrganizations {
      account {
        organizations {
          id
          name
        }
      }
    }
    """
    orgs = _graphql(org_query)["account"]["organizations"]
    all_channels: list[dict[str, Any]] = []
    chan_query = """
    query GetChannels($orgId: OrganizationId!) {
      channels(input: { organizationId: $orgId }) {
        id
        name
        service
        displayName
      }
    }
    """
    for org in orgs:
        chans = _graphql(chan_query, {"orgId": org["id"]}).get("channels", [])
        for c in chans:
            c["organizationName"] = org["name"]
            all_channels.append(c)
    return all_channels


def build_create_post_payload(
    channel_id: str,
    text: str,
    media_url: str | None = None,
    media_type: str | None = None,
    save_to_draft: bool = True,
    thumbnail_offset_ms: int = 2000,
    is_instagram: bool = False,
) -> tuple[str, dict[str, Any]]:
    post_input: dict[str, Any] = {
        "channelId": channel_id,
        "text": text,
        "schedulingType": "automatic",
        "mode": "addToQueue" if save_to_draft else "shareNow",
        "saveToDraft": save_to_draft,
    }
    if media_url and media_type == "video":
        post_input["assets"] = [
            {"video": {"url": media_url, "metadata": {"thumbnailOffset": thumbnail_offset_ms}}}
        ]
    elif media_url and media_type == "image":
        post_input["assets"] = [{"image": {"url": media_url}}]

    if is_instagram:
        post_input["metadata"] = {
            "instagram": {
                "type": "reel" if media_type == "video" else "post",
                "shouldShareToFeed": True,
            }
        }

    mutation = """
    mutation CreatePost($input: CreatePostInput!) {
      createPost(input: $input) {
        ... on PostActionSuccess {
          post {
            id
            text
            status
          }
        }
        ... on MutationError {
          message
        }
      }
    }
    """
    return mutation, {"input": post_input}


class BufferRejected(RuntimeError):
    """A definitive Buffer mutation failure."""


def create_post(
    channel_id: str,
    text: str,
    media_url: str | None = None,
    media_type: str | None = None,
    save_to_draft: bool = True,
    is_instagram: bool = False,
) -> dict[str, Any]:
    mutation, variables = build_create_post_payload(
        channel_id=channel_id,
        text=text,
        media_url=media_url,
        media_type=media_type,
        save_to_draft=save_to_draft,
        is_instagram=is_instagram,
    )
    result = _graphql(mutation, variables)["createPost"]
    post = result.get("post") or {}
    if result.get("message") or post.get("status") == "error":
        raise BufferRejected("Buffer rejected post")
    allowed = {"draft", "needs_approval"} if save_to_draft else {"scheduled", "sending", "sent"}
    if not isinstance(post.get("id"), str) or not post["id"] or post.get("status") not in allowed:
        raise RuntimeError("Unexpected Buffer receipt. Check delivery manually.")
    return result
