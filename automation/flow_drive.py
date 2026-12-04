"""Google Drive access for Flow episodes through a free service account.

The owner shares the folder casasemesforco-flow (with entrada/, processados/,
reprovados/) as Editor with the service account. This client only lists,
downloads, moves folders and writes a status note in folder metadata.
It has no delete or trash operation by design.
"""
import json
import os
from pathlib import Path
import urllib.parse

API = 'https://www.googleapis.com/drive/v3/files'
FOLDER = 'application/vnd.google-apps.folder'
ROOT_NAME = 'casasemesforco-flow'
SUBFOLDERS = ('entrada', 'processados', 'reprovados')
SECRET = 'GDRIVE_SERVICE_ACCOUNT_JSON'


class DriveUnavailable(RuntimeError):
    pass


def session_from_env():
    raw = os.getenv(SECRET, '').strip()
    if not raw:
        raise DriveUnavailable('FLOW_DRIVE_CREDENTIAL_MISSING')
    try:
        info = json.loads(raw)
    except ValueError:
        raise DriveUnavailable('FLOW_DRIVE_CREDENTIAL_INVALID_JSON') from None
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=['https://www.googleapis.com/auth/drive'])
    return AuthorizedSession(credentials), info.get('client_email', '')


class Drive:
    def __init__(self, session):
        self.session = session

    def _get(self, url, **params):
        response = self.session.get(url, params=params, timeout=60)
        if response.status_code in (401, 403):
            raise DriveUnavailable(f'FLOW_DRIVE_ACCESS_DENIED_HTTP_{response.status_code}')
        response.raise_for_status()
        return response

    def children(self, folder_id, folders=None):
        query = f"'{folder_id}' in parents and trashed = false"
        if folders is True:
            query += f" and mimeType = '{FOLDER}'"
        elif folders is False:
            query += f" and mimeType != '{FOLDER}'"
        items, token = [], None
        while True:
            params = dict(q=query, fields='nextPageToken, files(id, name, mimeType, size, md5Checksum, modifiedTime, description)',
                          pageSize=200, supportsAllDrives='true', includeItemsFromAllDrives='true')
            if token:
                params['pageToken'] = token
            data = self._get(API, **params).json()
            items += data.get('files', [])
            token = data.get('nextPageToken')
            if not token:
                return items

    def find_root(self, folder_id=None):
        if folder_id:
            return folder_id
        query = f"name = '{ROOT_NAME}' and mimeType = '{FOLDER}' and trashed = false"
        found = self._get(API, q=query, fields='files(id, name)', supportsAllDrives='true',
                          includeItemsFromAllDrives='true').json().get('files', [])
        if len(found) != 1:
            raise DriveUnavailable('FLOW_DRIVE_ROOT_NOT_SHARED_OR_AMBIGUOUS')
        return found[0]['id']

    def layout(self, root):
        found = {f['name']: f['id'] for f in self.children(root, folders=True)}
        missing = [name for name in SUBFOLDERS if name not in found]
        if missing:
            raise DriveUnavailable('FLOW_DRIVE_SUBFOLDERS_MISSING:' + ','.join(missing))
        return {name: found[name] for name in SUBFOLDERS}

    def download(self, file_id, target, limit=None):
        response = self.session.get(f'{API}/{urllib.parse.quote(file_id)}', params={'alt': 'media'},
                                    stream=True, timeout=120)
        if response.status_code in (401, 403):
            raise DriveUnavailable(f'FLOW_DRIVE_ACCESS_DENIED_HTTP_{response.status_code}')
        response.raise_for_status()
        total = 0
        with Path(target).open('wb') as out:
            for chunk in response.iter_content(1024 * 1024):
                total += len(chunk)
                if limit is not None and total > limit:
                    raise ValueError('FLOW_FILE_TOO_LARGE')
                out.write(chunk)
        return target

    def metadata(self, file_id):
        """File metadata, or None when it does not exist or is not shared with the account."""
        response = self.session.get(f'{API}/{urllib.parse.quote(file_id)}', timeout=60, params={
            'fields': 'id, name, mimeType, size, parents, trashed, md5Checksum', 'supportsAllDrives': 'true'})
        if response.status_code in (403, 404):
            return None
        if response.status_code == 401:
            raise DriveUnavailable('FLOW_DRIVE_ACCESS_DENIED_HTTP_401')
        response.raise_for_status()
        return response.json()

    def within(self, item, root_id, max_depth=6):
        """True only when the item sits somewhere under casasemesforco-flow."""
        parents, seen = list(item.get('parents') or []), set()
        for _ in range(max_depth):
            if root_id in parents:
                return True
            upper = []
            for parent in parents:
                if parent in seen:
                    continue
                seen.add(parent)
                meta = self.metadata(parent)
                upper += (meta or {}).get('parents') or []
            if not upper:
                return False
            parents = upper
        return False

    def move_file(self, file_id, to_id):
        """Move one file (e.g. from baixados/) into the episode folder; never copies or deletes."""
        meta = self.metadata(file_id) or {}
        current = [p for p in meta.get('parents') or [] if p != to_id]
        if to_id in (meta.get('parents') or []) and not current:
            return {'moved': True, 'already_there': True}
        params = {'addParents': to_id, 'removeParents': ','.join(current), 'fields': 'id, parents',
                  'supportsAllDrives': 'true'}
        response = self.session.patch(f'{API}/{urllib.parse.quote(file_id)}', params=params, json={}, timeout=60)
        if response.status_code >= 400:
            return {'moved': False, 'http_status': response.status_code}
        return {'moved': True, 'parents': response.json().get('parents', [])}

    def move(self, item_id, from_id, to_id, note):
        """Move a folder and leave the reason in its description; never deletes."""
        params = {'addParents': to_id, 'removeParents': from_id, 'fields': 'id, parents',
                  'supportsAllDrives': 'true'}
        response = self.session.patch(f'{API}/{urllib.parse.quote(item_id)}', params=params,
                                      json={'description': note[:4000]}, timeout=60)
        if response.status_code >= 400:
            # A metadata note alone still records the outcome where moving is refused.
            noted = self.session.patch(f'{API}/{urllib.parse.quote(item_id)}', params={'fields': 'id'},
                                       json={'description': note[:4000]}, timeout=60)
            return {'moved': False, 'http_status': response.status_code, 'noted': noted.status_code < 400}
        return {'moved': True, 'parents': response.json().get('parents', [])}
