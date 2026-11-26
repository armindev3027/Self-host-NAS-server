"""Bounded-memory, deterministic folder pages bound to directory identity."""
import base64
import heapq
import json
import os
from pathlib import Path
import time


def folder_page(target: Path, cursor=''):
    info=target.stat()
    identity=[str(target),info.st_dev,info.st_ino,info.st_mtime_ns]
    after=None
    if cursor:
        try:
            if len(cursor)>4096:raise ValueError()
            value=json.loads(base64.urlsafe_b64decode(cursor.encode()))
            if not isinstance(value,dict) or value['directory']!=identity:
                raise ValueError()
            key=value['after']
            if not isinstance(key,list) or len(key)!=3 or type(key[0]) is not bool or not all(isinstance(item,str) for item in key[1:]):
                raise ValueError()
            after=tuple(key)
        except (ValueError,TypeError,KeyError,UnicodeError) as exc:
            raise ValueError('Folder contents changed or the page expired; refresh this folder') from exc
    deadline=time.monotonic()+5
    def entries():
        with os.scandir(target) as children:
            for entry in children:
                if time.monotonic()>deadline:
                    raise ValueError('This folder is too large to browse within the safety limit; choose a smaller folder')
                if entry.is_symlink():continue
                directory=entry.is_dir(follow_symlinks=False)
                if not directory and not entry.is_file(follow_symlinks=False):continue
                key=(not directory,entry.name.casefold(),entry.name)
                if after is None or key>after:
                    yield key,{'name':entry.name,'path':entry.path,'directory':directory}
    page=heapq.nsmallest(201,entries(),key=lambda item:item[0])
    final=target.stat()
    if identity != [str(target),final.st_dev,final.st_ino,final.st_mtime_ns]:
        raise ValueError('Folder contents changed while loading; refresh this folder')
    more=len(page)>200
    next_cursor=base64.urlsafe_b64encode(json.dumps({'directory':identity,'after':page[199][0]},ensure_ascii=True).encode()).decode() if more else ''
    return {'items':[item[1] for item in page[:200]],'has_more':more,'next_cursor':next_cursor,'page_cursor':cursor}
