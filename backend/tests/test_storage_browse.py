import os
import pytest
from app.services.storage_browse import folder_page


def test_paging_can_reach_every_folder_after_the_first_200(tmp_path):
    for i in range(450): (tmp_path/f'folder-{i:03}').mkdir()
    (tmp_path/'a-file.txt').write_text('file follows folders')
    names=[]
    cursor=''
    while True:
        page=folder_page(tmp_path,cursor)
        names.extend(item['name'] for item in page['items'])
        assert len(page['items'])<=200
        if not page['has_more']:break
        cursor=page['next_cursor']
    assert names==[f'folder-{i:03}' for i in range(450)]+['a-file.txt']
    assert len(names)==len(set(names))


def test_changed_directory_or_other_folder_needs_refresh(tmp_path):
    for i in range(201):(tmp_path/str(i)).mkdir()
    cursor=folder_page(tmp_path)['next_cursor']
    other=tmp_path/'new-folder';other.mkdir()
    for path in (tmp_path,other):
        with pytest.raises(ValueError,match='refresh'):
            folder_page(path,cursor)


@pytest.mark.parametrize('cursor',['not-base64','W10=','e30='])
def test_invalid_cursor_does_not_escape_folder(tmp_path,cursor):
    with pytest.raises(ValueError,match='refresh'):
        folder_page(tmp_path,cursor)


@pytest.mark.skipif(os.name!='posix',reason='Linux link semantics')
def test_browsing_excludes_symbolic_links(tmp_path):
    (tmp_path/'regular').mkdir()
    (tmp_path/'redirect').symlink_to('/etc',target_is_directory=True)
    assert [item['name'] for item in folder_page(tmp_path)['items']]==['regular']
