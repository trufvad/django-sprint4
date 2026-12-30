import io
import re
import os
import subprocess
import sys
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse
from django.utils import timezone
from PIL import Image

from blog.models import Category, Comment, Post

pytestmark = pytest.mark.django_db


@pytest.fixture
def records(db):
    user_model = get_user_model()
    owner = user_model.objects.create_user('owner', 'owner@example.com',
                                           'Secure-password-827!')
    other = user_model.objects.create_user('other', 'other@example.com',
                                           'Secure-password-828!')
    category = Category.objects.create(title='Public',
                                       description='test',
                                       slug='public')
    post = Post.objects.create(title='Visible',
                               text='Body',
                               author=owner,
                               category=category,
                               pub_date=timezone.now() - timedelta(days=1))
    comment = Comment.objects.create(post=post, author=other, text='Original')
    return owner, other, category, post, comment


def signed_in(user):
    client = Client()
    client.force_login(user)
    return client


def post_data(category, **extra):
    data = dict(title='Created',
                text='Body',
                category=category.pk,
                location='',
                pub_date='2025-01-01T12:00',
                is_published=True)
    data.update(extra)
    return data


@pytest.mark.parametrize(
    'action',
    ['create', 'edit', 'delete', 'comment', 'edit_comment', 'delete_comment'])
def test_anonymous_mutation_redirects_without_change(records, action):
    _, _, category, post, comment = records
    routes = {
        'create':
        reverse('blog:create_post'),
        'edit':
        reverse('blog:edit_post', args=[post.pk]),
        'delete':
        reverse('blog:delete_post', args=[post.pk]),
        'comment':
        reverse('blog:add_comment', args=[post.pk]),
        'edit_comment':
        reverse('blog:edit_comment', args=[post.pk, comment.pk]),
        'delete_comment':
        reverse('blog:delete_comment', args=[post.pk, comment.pk]),
    }
    response = Client().post(routes[action], post_data(category))
    assert response.status_code == 302
    assert response.url.startswith('/auth/login/?next=')
    assert Post.objects.count() == Comment.objects.count() == 1
    post.refresh_from_db()
    comment.refresh_from_db()
    assert post.title == 'Visible' and comment.text == 'Original'


@pytest.mark.parametrize(
    'action', ['edit_post', 'delete_post', 'edit_comment', 'delete_comment'])
def test_other_user_direct_post_cannot_modify(records, action):
    owner, other, category, post, comment = records
    actor = other if action.endswith('post') else owner
    args = [post.pk] if action.endswith('post') else [post.pk, comment.pk]
    response = signed_in(actor).post(reverse('blog:' + action, args=args),
                                     post_data(category))
    assert response.status_code == 302
    post.refresh_from_db()
    comment.refresh_from_db()
    assert post.title == 'Visible' and comment.text == 'Original'


@pytest.mark.parametrize('action', ['edit_comment', 'delete_comment'])
@pytest.mark.parametrize('method', ['get', 'post'])
def test_comment_id_must_belong_to_url_post(records, action, method):
    owner, other, category, _, comment = records
    second = Post.objects.create(title='Second',
                                 text='Body',
                                 author=owner,
                                 category=category,
                                 pub_date=timezone.now())
    url = reverse('blog:' + action, args=[second.pk, comment.pk])
    response = getattr(signed_in(other), method)(url, {'text': 'Tampered'})
    assert response.status_code == 404
    comment.refresh_from_db()
    assert comment.text == 'Original'


@pytest.mark.parametrize('kind', ['hidden', 'future', 'category'])
def test_private_post_visibility_and_comment_access(records, kind):
    owner, other, category, post, comment = records
    if kind == 'hidden':
        post.is_published = False
    elif kind == 'future':
        post.pub_date = timezone.now() + timedelta(days=1)
    else:
        category.is_published = False
        category.save()
    post.save()
    detail = reverse('blog:post_detail', args=[post.pk])
    assert signed_in(owner).get(detail).status_code == 200
    for client in (Client(), signed_in(other)):
        assert client.get(detail).status_code == 404
        profile = client.get(reverse('blog:profile', args=[owner.username]))
        assert list(profile.context['page_obj']) == []
    for action in ('add_comment', 'edit_comment', 'delete_comment'):
        args = [post.pk] if action == 'add_comment' else [post.pk, comment.pk]
        assert signed_in(other).post(reverse('blog:' + action, args=args), {
            'text': 'Tampered'
        }).status_code == 404
    comment.refresh_from_db()
    assert comment.text == 'Original'


def test_scheduled_visibility_recomputed_on_each_request(records):
    _, _, _, post, _ = records
    scheduled = timezone.now() + timedelta(hours=1)
    post.pub_date = scheduled
    post.save()
    with patch('blog.services.timezone.now',
               return_value=scheduled - timedelta(microseconds=1)):
        assert list(Client().get('/').context['page_obj']) == []
    with patch('blog.services.timezone.now', return_value=scheduled):
        assert [p.pk
                for p in Client().get('/').context['page_obj']] == [post.pk]


@pytest.mark.parametrize('target', ['post', 'comment'])
def test_get_confirmation_and_csrf_delete(records, target):
    owner, other, _, post, comment = records
    actor, obj = (owner, post) if target == 'post' else (other, comment)
    args = [post.pk] if target == 'post' else [post.pk, comment.pk]
    url = reverse('blog:delete_' + target, args=args)
    client = Client(enforce_csrf_checks=True)
    client.force_login(actor)
    assert client.get(url).status_code == 200
    assert type(obj).objects.filter(pk=obj.pk).exists()
    assert client.post(url).status_code == 403
    response = client.post(
        url, {'csrfmiddlewaretoken': client.cookies['csrftoken'].value})
    assert response.status_code == 302
    assert not type(obj).objects.filter(pk=obj.pk).exists()


def test_server_assigns_authors_and_ignores_privileged_fields(records):
    owner, other, category, post, _ = records
    client = signed_in(other)
    response = client.post(
        reverse('blog:create_post'),
        post_data(category, author=owner.pk, is_published=False))
    assert response.status_code == 302
    created = Post.objects.get(title='Created')
    assert created.author == other and not created.is_published
    client.post(reverse('blog:add_comment', args=[post.pk]), {
        'text': 'New comment',
        'author': owner.pk,
        'post': created.pk,
    })
    comment = Comment.objects.get(text='New comment')
    assert comment.author == other and comment.post == post
    client.post(
        reverse('blog:edit_profile'), {
            'username': 'renamed',
            'first_name': 'New',
            'last_name': 'Name',
            'email': 'new@example.com',
            'id': owner.pk,
            'is_staff': True,
            'is_superuser': True,
        })
    other.refresh_from_db()
    owner.refresh_from_db()
    assert other.username == 'renamed' and not other.is_staff
    assert not other.is_superuser and owner.username == 'owner'


def test_invalid_bound_forms_display_errors(records):
    owner, _, _, post, comment = records
    client = signed_in(owner)
    urls = [
        reverse('blog:create_post'),
        reverse('blog:edit_post', args=[post.pk]),
        reverse('blog:edit_profile')
    ]
    for url in urls:
        response = client.post(url, {})
        assert response.status_code == 200
        assert response.context['form'].errors
    response = signed_in(comment.author).post(
        reverse('blog:edit_comment', args=[post.pk, comment.pk]), {})
    assert response.context['form'].errors


def test_profile_for_username_edit_is_public(records):
    owner = records[0]
    owner.username = 'edit'
    owner.save()
    assert Client().get(reverse('blog:profile',
                                args=['edit'])).status_code == 200


def test_deleted_category_owner_can_still_read_posts(records):
    owner, other, category, post, _ = records
    category.delete()
    client = signed_in(owner)
    for url in (reverse('blog:profile', args=[owner.username]),
                reverse('blog:post_detail', args=[post.pk])):
        assert client.get(url).status_code == 200
    post.refresh_from_db()
    assert post.category_id is None
    assert signed_in(other).get(reverse('blog:post_detail',
                                        args=[post.pk])).status_code == 404


def test_default_secret_is_stable_between_processes(settings):
    env = os.environ.copy()
    env.pop('DJANGO_SECRET_KEY', None)
    code = ('import hashlib; from blogicum.settings import SECRET_KEY; '
            'print(hashlib.sha256(SECRET_KEY.encode()).hexdigest())')
    hashes = [
        subprocess.check_output([sys.executable, '-c', code],
                                cwd=settings.BASE_DIR,
                                env=env,
                                text=True).strip() for _ in range(2)
    ]
    assert hashes[0] == hashes[1]


@pytest.mark.parametrize('listing', ['index', 'category_posts', 'profile'])
def test_pagination_counters_and_constant_queries(records, listing):
    owner, _, category, post, _ = records
    args = {
        'index': [],
        'category_posts': [category.slug],
        'profile': [owner.username]
    }[listing]
    url = reverse('blog:' + listing, args=args)
    client = Client()
    with CaptureQueriesContext(connection) as few:
        first = client.get(url)
    assert first.status_code == 200
    for number in range(14):
        Post.objects.create(title=f'Post {number}',
                            text='Body',
                            author=owner,
                            category=category,
                            pub_date=timezone.now())
    with CaptureQueriesContext(connection) as many:
        response = client.get(url)
    assert response.status_code == 200
    assert len(many) == len(few)
    assert len(response.context['page_obj']) == 10
    assert response.context['page_obj'].paginator.count == 15
    assert len(client.get(url, {'page': 2}).context['page_obj']) == 5
    assert client.get(url, {'page': 'invalid'}).status_code == 200
    counted = client.get(url, {'page': 2}).context['page_obj']
    assert next(p for p in counted if p.pk == post.pk).comment_count == 1


def test_image_upload_render_and_edit_preserves_image(records, tmp_path,
                                                      settings):
    owner, _, category, _, _ = records
    settings.MEDIA_ROOT = tmp_path
    buffer = io.BytesIO()
    Image.new('RGB', (2, 2), 'red').save(buffer, format='PNG')
    upload = SimpleUploadedFile('test.png', buffer.getvalue(), 'image/png')
    client = signed_in(owner)
    response = client.post(reverse('blog:create_post'),
                           post_data(category, image=upload))
    assert response.status_code == 302
    post = Post.objects.get(title='Created')
    assert post.image.storage.exists(post.image.name)
    urls = [
        '/',
        reverse('blog:profile', args=[owner.username]),
        reverse('blog:category_posts', args=[category.slug]),
        reverse('blog:post_detail', args=[post.pk])
    ]
    for url in urls:
        assert post.image.url in client.get(url).content.decode()
    client.post(reverse('blog:edit_post', args=[post.pk]), post_data(category))
    post.refresh_from_db()
    assert post.image


def fail_view(request):
    raise RuntimeError('Test-only error')


def test_error_statuses_and_templates(records):
    from blogicum.urls import urlpatterns as project_patterns

    with override_settings(DEBUG=False):
        assert Client().get('/missing/').status_code == 404
        assert Client(
            enforce_csrf_checks=True).post('/auth/login/').status_code == 403
        import types
        test_urls = types.ModuleType('test_errors_urlconf')
        test_urls.urlpatterns = [path('crash/', fail_view)] + project_patterns
        test_urls.handler500 = 'pages.views.server_error'
        with override_settings(ROOT_URLCONF=test_urls):
            response = Client(raise_request_exception=False).get('/crash/')
        assert response.status_code == 500
        assert 'pages/500.html' in [t.name for t in response.templates]


def test_auth_registration_change_reset_file_mail(records, tmp_path):
    owner = records[0]
    client = Client()
    response = client.post(
        reverse('registration'), {
            'username': 'newuser',
            'password1': 'New-user-pass-762!',
            'password2': 'New-user-pass-762!',
        })
    assert response.status_code == 302
    assert get_user_model().objects.filter(username='newuser').exists()
    with override_settings(
            EMAIL_BACKEND='django.core.mail.backends.filebased.EmailBackend',
            EMAIL_FILE_PATH=tmp_path,
    ):
        response = client.post(reverse('password_reset'),
                               {'email': owner.email})
        assert response.status_code == 302
    letters = list(tmp_path.glob('*.log'))
    assert len(letters) == 1
    body = letters[0].read_text(encoding='utf-8')
    reset = re.search(r'http://testserver(/auth/reset/[^\s]+)', body).group(1)
    response = client.get(reset)
    assert response.status_code == 302
    assert client.get(response.url).status_code == 200
    response = client.post(response.url, {
        'new_password1': 'Reset-pass-826!',
        'new_password2': 'Reset-pass-826!'
    })
    assert response.status_code == 302
    assert client.login(username=owner.username, password='Reset-pass-826!')
    response = client.post(
        reverse('password_change'), {
            'old_password': 'Reset-pass-826!',
            'new_password1': 'Changed-pass-827!',
            'new_password2': 'Changed-pass-827!',
        })
    assert response.status_code == 302
    assert client.get(reverse('password_change_done')).status_code == 200
    assert client.post(reverse('logout')).status_code == 200
    assert client.login(username=owner.username, password='Changed-pass-827!')
