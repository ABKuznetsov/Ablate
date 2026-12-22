"""Check wheel RECORD and CRCs with only the Python standard library."""
import base64
import csv
import hashlib
import io


def verify_record(archive, members, record):
    # Only the manifest itself may be unhashed. Reading also verifies each ZIP CRC.
    seen = set()
    text = archive.read(record).decode("utf-8")
    for row in csv.reader(io.StringIO(text, newline=""), strict=True):
        if len(row) != 3 or row[0] not in members or row[0] in seen:
            raise ValueError("Неверная запись в RECORD пакета.")
        name, digest, size = row
        seen.add(name)
        if name == record and not digest and not size:
            continue
        method, _, expected = digest.partition("=")
        if method not in ("sha256", "sha384", "sha512") or size != str(members[name].file_size):
            raise ValueError("Не удалось проверить размер или хэш файла в RECORD.")
        actual = hashlib.new(method, archive.read(name)).digest()
        if base64.urlsafe_b64encode(actual).rstrip(b"=").decode("ascii") != expected:
            raise ValueError("Контрольная сумма файла в RECORD не совпадает.")
    if seen != members.keys():
        raise ValueError("В RECORD указаны не все файлы пакета.")

