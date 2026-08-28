#  This file is part of the VIDEOconvertor distribution.
#  Copyright (c) 2021 vasusen-code ; All rights reserved.
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, version 3.
#
#  This program is distributed in the hope that it will be useful, but
#  WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
#  General Public License for more details.
#
#  License can be found in < https://github.com/vasusen-code/VIDEOconvertor/blob/public/LICENSE> .

import asyncio
import os
import time
from datetime import datetime as dt

from ethon.pyfunc import video_metadata
from ethon.telefunc import fast_download, fast_upload
from telethon.tl.types import DocumentAttributeVideo

from LOCAL.localisation import SUPPORT_LINK, JPG, JPG3
from LOCAL.utils import humanbytes
from ratio_engine import compress_to_ratio
from .. import BOT_UN


async def ratio_compress(event, msg, ratio=1000):
    """Compress the replied video down to about 1/`ratio` of its size."""
    Drone = event.client
    edit = await Drone.send_message(event.chat_id, "Trying to process.", reply_to=msg.id)
    file = msg.media.document if hasattr(msg.media, "document") else msg.media
    stamp = dt.now().isoformat("_", "seconds")
    name = "media_" + stamp + ".mp4"
    out = "out_" + stamp + ".mkv"
    DT = time.time()
    try:
        await fast_download(name, file, Drone, edit, DT, "**DOWNLOADING:**")
    except Exception as e:
        print(e)
        return await edit.edit(
            f"An error occured while downloading.\n\nContact [SUPPORT]({SUPPORT_LINK})",
            link_preview=False,
        )
    await edit.edit(f"**COMPRESSING** to 1:{int(ratio)} ...\n\nThis is a heavy re-encode, please wait.")
    try:
        info = await asyncio.get_event_loop().run_in_executor(
            None, compress_to_ratio, name, out, ratio
        )
    except Exception as e:
        print(e)
        os.remove(name)
        return await edit.edit(
            f"An error occured while compressing.\n\nContact [SUPPORT]({SUPPORT_LINK})",
            link_preview=False,
        )
    text = (
        f"**COMPRESSED by** : @{BOT_UN}\n\n"
        f"before : `{humanbytes(info['input_bytes'])}`\n"
        f"after : `{humanbytes(info['output_bytes'])}`\n"
        f"ratio : `{info['ratio']:.0f}:1` (asked `{int(ratio)}:1`)\n"
        f"output : `{info['width']}px @ {info['fps']}fps, {info['codec']}, "
        f"{info['video_kbps']}kbps`"
    )
    UT = time.time()
    try:
        uploader = await fast_upload(out, out, UT, Drone, edit, "**UPLOADING:**")
        try:
            metadata = video_metadata(out)
            attributes = [
                DocumentAttributeVideo(
                    duration=metadata["duration"],
                    w=metadata["width"],
                    h=metadata["height"],
                    supports_streaming=True,
                )
            ]
            await Drone.send_file(
                event.chat_id, uploader, caption=text, thumb=JPG3,
                attributes=attributes, force_document=False,
            )
        except Exception:
            await Drone.send_file(
                event.chat_id, uploader, caption=text, thumb=JPG, force_document=True
            )
    except Exception as e:
        print(e)
        return await edit.edit(
            f"An error occured while uploading.\n\nContact [SUPPORT]({SUPPORT_LINK})",
            link_preview=False,
        )
    await edit.delete()
    os.remove(name)
    os.remove(out)
