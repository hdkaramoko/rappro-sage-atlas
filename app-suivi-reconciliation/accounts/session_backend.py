"""Django DB sessions with an idle deadline independent of incidental saves.

The existing django_session.expire_date is the only expiry authority. Saving
messages or polling must not move it; only touch() can extend a live session.
Existing signed Django DB sessions remain readable and clearsessions still works.
"""

from datetime import timedelta

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.backends.db import SessionStore as DatabaseSessionStore
from django.db import router
from django.db.models import Value
from django.db.models.functions import Greatest
from django.utils import timezone


class SessionStore(DatabaseSessionStore):
    idle_expires_at = None

    def load(self):
        session = self._get_session_from_db()
        self.idle_expires_at = session.expire_date if session else None
        return self.decode(session.session_data) if session else {}

    async def aload(self):
        return await sync_to_async(self.load)()

    def create_model_instance(self, data):
        instance = super().create_model_instance(data)
        self.idle_expires_at = instance.expire_date
        return instance

    def save(self, must_create=False):
        if must_create or self.session_key is None:
            return super().save(must_create=must_create)
        data = self._get_session(no_load=False)
        updated = self.model.objects.using(router.db_for_write(self.model)).filter(
            session_key=self.session_key, expire_date__gt=timezone.now(),
        ).update(session_data=self.encode(data))
        if not updated:
            # Never recreate a session deleted by logout in a concurrent tab.
            raise UpdateError

    async def asave(self, must_create=False):
        return await sync_to_async(self.save)(must_create=must_create)

    def touch(self):
        """Atomically extend an unexpired row, without reviving or shortening it."""
        now = timezone.now()
        deadline = now + timedelta(seconds=settings.SESSION_IDLE_TIMEOUT_SECONDS)
        rows = self.model.objects.using(router.db_for_write(self.model)).filter(
            session_key=self.session_key, expire_date__gt=now)
        if not rows.update(expire_date=Greatest("expire_date", Value(deadline))):
            return False
        self.idle_expires_at = rows.values_list("expire_date", flat=True).first()
        return self.idle_expires_at is not None
