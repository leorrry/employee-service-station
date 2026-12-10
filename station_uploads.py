"""限制上传落盘大小，并保留每个文件的处理结果。"""

import os


def save_upload(file, path, limit):
    size = 0
    created = False
    try:
        with open(path, 'xb') as target:
            created = True
            while True:
                chunk = file.stream.read(min(1024 * 1024, limit - size + 1))
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ValueError('超过单个文件大小限制')
                target.write(chunk)
        return size
    except (OSError, ValueError):
        if created:
            remove_upload(path)
        raise


def remove_upload(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def upload_message(prefix, files, failed):
    message = prefix + '%d 个文件' % len(files)
    for item in failed:
        message += '\n%s：%s' % (item['name'], item['reason'])
    return message


def save_batch(files, folder, allowed, limit, safe_name, stored_name, record, conn, logger,
               after_success=None):
    saved, failed, paths = [], [], []
    try:
        with conn:
            for file in files:
                name = safe_name(file.filename)
                ext = os.path.splitext(name)[1].lower()
                if ext not in allowed:
                    failed.append({'name': name, 'reason': '不支持该文件格式'})
                    continue
                stored = stored_name(ext)
                path = os.path.join(folder, stored)
                try:
                    size = save_upload(file, path, limit)
                except ValueError as error:
                    failed.append({'name': name, 'reason': str(error)})
                    continue
                paths.append(path)
                record(name, stored, path, size)
                saved.append(name)
            if saved and after_success:
                after_success()
    except Exception:
        for path in paths:
            try:
                remove_upload(path)
            except OSError:
                logger.exception('Could not remove an uncommitted upload')
        raise
    return saved, failed
