"""Realtime component: live delivery of stored group messages to open conversations."""

# @trace -> node:Realtime, UC-4, REQ-4, REQ-9, NFR-2
# @trace -> node:Realtime, UC-6, REQ-7, NFR-2

from group_chat.realtime.hub import RealtimeHub

__all__ = ["RealtimeHub"]
