"""Private named POSIX workspace: bounded reader and locked atomic writer."""
from __future__ import annotations

from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import stat
import tempfile

BACKUP_LIMIT=2*1024*1024


class DiskError(RuntimeError):
    pass


@dataclass(frozen=True)
class Fingerprint:
    device: int
    inode: int
    size: int
    modified: int
    changed: int

    @classmethod
    def of(cls, stamp):
        if not stat.S_ISREG(stamp.st_mode):
            raise DiskError('Нужен обычный локальный файл JSON.')
        return cls(stamp.st_dev,stamp.st_ino,stamp.st_size,stamp.st_mtime_ns,stamp.st_ctime_ns)


def read_named(path):
    """The named regular file must not change while bytes are being read."""
    flags=os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
    try:
        descriptor=os.open(path,flags)
        with os.fdopen(descriptor,'rb') as handle:
            fingerprint=Fingerprint.of(os.fstat(handle.fileno()))
            if fingerprint.size>BACKUP_LIMIT:
                raise DiskError('Рабочий JSON превышает 2 МиБ.')
            content=handle.read(BACKUP_LIMIT+1)
            if (len(content)!=fingerprint.size or
                    Fingerprint.of(os.fstat(handle.fileno()))!=fingerprint):
                raise DiskError('Рабочий JSON изменился во время чтения.')
        if Fingerprint.of(Path(path).lstat())!=fingerprint:
            raise DiskError('Рабочий JSON изменился во время чтения.')
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise DiskError('Локальный JSON недоступен. Проверьте путь и права.') from exc
    return content,fingerprint


def backup_bytes(path):
    try:
        content,_=read_named(path)
        return content
    except FileNotFoundError as exc:
        raise DiskError('Файл резервной копии не найден.') from exc


class RecipeDisk:
    def __init__(self,path):
        raw=Path(path).absolute()
        self.lock_fd=None
        self.expected=None
        try:
            parent=raw.parent.resolve(strict=True)
            if not parent.is_dir():
                raise NotADirectoryError()
            self.target=parent/raw.name
        except (OSError,RuntimeError) as exc:
            raise DiskError('Папка рабочего файла не найдена или недоступна.') from exc
        name=self.target.with_name(self.target.name+'.lock')
        try:
            fd=os.open(name,os.O_RDWR|os.O_CREAT|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0),0o600)
            self.lock_fd=fd
            Fingerprint.of(os.fstat(fd))
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except (OSError,DiskError) as exc:
            self.close()
            raise DiskError('Рабочий файл уже открыт другим экземпляром или недоступен.') from exc

    def __enter__(self):
        return self

    def __exit__(self,*_error):
        self.close()

    def close(self):
        fd,self.lock_fd=self.lock_fd,None
        if fd is not None:
            os.close(fd)

    def current(self):
        self._open()
        try:
            content,self.expected=read_named(self.target)
            return content
        except FileNotFoundError:
            self.expected=None
            return None

    def _open(self):
        if self.lock_fd is None:
            raise DiskError('Рабочий файл закрыт.')

    def _unchanged(self,only_new):
        self._open()
        try:
            stamp=self.target.lstat()
        except FileNotFoundError:
            stamp=None
        if only_new and stamp is not None:
            raise DiskError('Файл назначения уже существует. Выберите новое имя; ничего не перезаписано.')
        actual=Fingerprint.of(stamp) if stamp is not None else None
        if actual!=self.expected:
            raise DiskError('Рабочий JSON изменился вне приложения. Остановите его и проверьте копию.')
        if stamp is not None and not stamp.st_mode&0o222:
            raise DiskError('Рабочий JSON доступен только для чтения.')

    def write(self,content,*,only_new=False):
        if len(content)>BACKUP_LIMIT:
            raise DiskError('Рабочий JSON превышает 2 МиБ.')
        temporary=None
        try:
            self._unchanged(only_new)
            with tempfile.NamedTemporaryFile(dir=self.target.parent,prefix='.recipe-book-',delete=False) as handle:
                temporary=Path(handle.name)
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
                staged=Fingerprint.of(os.fstat(handle.fileno()))
            self._unchanged(only_new)
            if only_new:
                try:
                    os.link(temporary,self.target)
                except FileExistsError as exc:
                    raise DiskError('Файл назначения уже существует; ничего не перезаписано.') from exc
                # This handle is used for one terminal restore only.
                self._flush_parent()
            else:
                os.replace(temporary,self.target)
                # Rename may update ctime. Capture the durable name without silently
                # accepting any different inode if another program touches the path.
                now=Fingerprint.of(self.target.lstat())
                if (now.device,now.inode,now.size,now.modified)!=(staged.device,staged.inode,staged.size,staged.modified):
                    raise DiskError('Рабочий JSON изменился после записи. Откройте его заново.')
                self.expected=now
                self._flush_parent()
        except OSError as exc:
            raise DiskError('Не удалось записать рабочий JSON. Проверьте права и свободное место.') from exc
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def _flush_parent(self):
        try:
            fd=os.open(self.target.parent,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            # Some filesystems reject fsync on directories after the file commit.
            pass
