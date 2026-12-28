import asyncio
import os
from tempfile import SpooledTemporaryFile

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.storage.base import RemoteObject, StorageError
from app.storage.bot_api import BotAPIStorage


class BaleStorage(BotAPIStorage):
    name = 'bale'
    origin = 'https://tapi.bale.ai'
    encoded_prefix = 'telehost:bale:aes-ctr:v1:'

    async def upload(self, file, filename, content_type):
        # Bale inspects document bytes even when the multipart name is .bin.
        # The key travels only in our database manifest; the chat gets opaque bytes.
        key, nonce = os.urandom(32), os.urandom(16)
        cipher = Cipher(algorithms.AES(key), modes.CTR(nonce)).encryptor()
        with SpooledTemporaryFile(max_size=1024 * 1024) as encoded:
            await asyncio.to_thread(file.seek, 0)
            while chunk := await asyncio.to_thread(file.read, 64 * 1024):
                await asyncio.to_thread(encoded.write, cipher.update(chunk))
            await asyncio.to_thread(encoded.write, cipher.finalize())
            await asyncio.to_thread(encoded.seek, 0)
            remote = await super().upload(encoded, filename, content_type)
        return RemoteObject(self.encoded_prefix + key.hex() + ':' + nonce.hex() + ':' + remote.file_id,
                            remote.message_id, remote.message_ids, remote.chat_id)

    async def download(self, remote_id, target, limit):
        if not remote_id.startswith(self.encoded_prefix):
            return await super().download(remote_id, target, limit)
        try:
            key_hex, nonce_hex, inner_id = remote_id[len(self.encoded_prefix):].split(':', 2)
            key, nonce = bytes.fromhex(key_hex), bytes.fromhex(nonce_hex)
            if len(key) != 32 or len(nonce) != 16 or not inner_id:
                raise ValueError
        except ValueError as exc:
            raise StorageError('Invalid Bale encoded file manifest') from exc
        cipher = Cipher(algorithms.AES(key), modes.CTR(nonce)).decryptor()
        with SpooledTemporaryFile(max_size=1024 * 1024) as encoded:
            await super().download(inner_id, encoded, limit)
            while chunk := await asyncio.to_thread(encoded.read, 64 * 1024):
                await asyncio.to_thread(target.write, cipher.update(chunk))
            await asyncio.to_thread(target.write, cipher.finalize())
        await asyncio.to_thread(target.seek, 0)

    async def download_range(self, remote_id, target, limit, start, end):
        if not remote_id.startswith(self.encoded_prefix):
            return await super().download_range(remote_id, target, limit, start, end)
        try:
            key_hex, nonce_hex, inner_id = remote_id[len(self.encoded_prefix):].split(':', 2)
            key, nonce = bytes.fromhex(key_hex), bytes.fromhex(nonce_hex)
            if len(key) != 32 or len(nonce) != 16 or not inner_id:
                raise ValueError
        except ValueError as exc:
            raise StorageError('Invalid Bale encoded file manifest') from exc
        if not inner_id.startswith(self.range_manifest_prefix):
            return False
        with SpooledTemporaryFile(max_size=1024 * 1024) as encoded:
            await super().download_range(inner_id, encoded, limit, start, end)
            block_number, skip = divmod(start, 16)
            counter = ((int.from_bytes(nonce, 'big') + block_number) % (1 << 128)).to_bytes(16, 'big')
            cipher = Cipher(algorithms.AES(key), modes.CTR(counter)).decryptor()
            if skip:
                cipher.update(b'\x00' * skip)
            while chunk := await asyncio.to_thread(encoded.read, 64 * 1024):
                await asyncio.to_thread(target.write, cipher.update(chunk))
            await asyncio.to_thread(target.write, cipher.finalize())
        await asyncio.to_thread(target.seek, 0)
        return True
