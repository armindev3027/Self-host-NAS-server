"""Stdlib-only locked recovery identity check for isolated native helpers."""
import grp
import os
import pwd
import re
import subprocess


def confirm(row):
    name=row['target']
    if not isinstance(name,str) or not re.fullmatch(r'[a-z][a-z0-9_-]{1,24}',name) or any(type(row[k]) is not int or not 20000 <= row[k] < 60000 for k in ('uid','gid')) or row['uid']!=row['gid']:
        raise ValueError('Invalid reserved local identity')
    user=pwd.getpwnam(name);group=grp.getgrgid(user.pw_gid)
    groups=sorted({grp.getgrgid(i).gr_name for i in os.getgrouplist(name,user.pw_gid)})
    result=subprocess.run(['/usr/bin/getent','shadow',name],capture_output=True,text=True,timeout=5,check=False)
    fields=result.stdout.rstrip('\n').split(':')
    if user.pw_uid!=row['uid'] or user.pw_gid!=row['gid'] or group.gr_name!=name or groups!=[name] or user.pw_dir!='/nonexistent' or user.pw_shell not in ('/usr/sbin/nologin','/sbin/nologin') or result.returncode or len(fields)!=9 or fields[0]!=name or not fields[1].startswith(('!','*')):
        raise ValueError('Reserved local identity is no longer locked and private')
    return {'name':name,'uid':user.pw_uid,'gid':user.pw_gid,'groups':groups,'shell':user.pw_shell,'unix_password_locked':True}
