"""Stdlib-only native-clone configuration and local identity binding."""
import os


def unix_bindings(names):
    import pwd,grp
    result={}
    for name in sorted(names):
        user=pwd.getpwnam(name)
        result[name]={'uid':user.pw_uid,'gid':user.pw_gid,'home':user.pw_dir,'shell':user.pw_shell,
                      'groups':sorted((grp.getgrgid(g).gr_name,g) for g in set(os.getgrouplist(name,user.pw_gid)))}
    return result
