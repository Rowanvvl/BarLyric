"""调试用：打印当前所有 SMTC 媒体会话信息。"""
import asyncio
import datetime as dt

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as Manager,
)


async def main():
    mgr = await Manager.request_async()
    for s in mgr.get_sessions():
        props = await s.try_get_media_properties_async()
        tl = s.get_timeline_properties()
        pb = s.get_playback_info()
        print("app     :", s.source_app_user_model_id)
        print("title   :", props.title, "| artist:", props.artist, "| album:", props.album_title)
        print("status  :", pb.playback_status)
        print("position:", tl.position, "end:", tl.end_time, "updated:", tl.last_updated_time,
              "now:", dt.datetime.now(dt.timezone.utc))
        print("-" * 40)


asyncio.run(main())
