from django.contrib.auth.models import Group

from accounts import roles
from accounts.models import User
from library.models import ProductionTemplate
from productions.models import Batch, SourceFile, Video


def member(username="membre"):
    user = User.objects.create_user(username, password="motdepasse-test")
    user.groups.add(Group.objects.get(name=roles.MEMBER))
    return User.objects.get(pk=user.pk)  # recharge pour vider le cache des permissions


def administrator(username="admin"):
    user = User.objects.create_user(username, password="motdepasse-test")
    user.groups.add(Group.objects.get(name=roles.ADMIN))
    return User.objects.get(pk=user.pk)


def template(**kwargs):
    kwargs.setdefault("name", "Culte du dimanche")
    return ProductionTemplate.objects.create(**kwargs)


def video(*, status=Video.Status.TO_VALIDATE, user=None, tpl=None, **kwargs):
    tpl = tpl or ProductionTemplate.objects.first() or template()
    user = user or User.objects.first() or member()
    batch = Batch.objects.create(template=tpl, created_by=user, status=Batch.Status.ANALYZED)
    return Video.objects.create(batch=batch, template=tpl, created_by=user, status=status, **kwargs)


def source(video, name="Voice 001.m4a"):
    return SourceFile.objects.create(batch=video.batch, file=f"sources/{name}", original_name=name)
