from datetime import timedelta

import pytest
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.db import models
from django.test import Client
from django.urls import resolve, reverse
from django.utils import timezone

from blog.forms import PostForm
from blog.models import Category, Comment, Location, Post
from blog.services import posts_with_details, public_posts

pytestmark = pytest.mark.django_db


@pytest.fixture
def exam_records():
    user = get_user_model().objects.create_user('exam.author')
    category = Category.objects.create(title='Exam', slug='exam')
    post = Post.objects.create(
        title='Exam post',
        text='Text',
        author=user,
        category=category,
        pub_date=timezone.now() - timedelta(days=1),
    )
    return user, category, post


def test_author_form_exposes_publication_controls_not_author_or_created_at():
    form = PostForm()
    assert {'is_published', 'pub_date', 'image'} <= form.fields.keys()
    assert 'author' not in form.fields
    assert 'created_at' not in form.fields


def test_author_can_unpublish_and_republish(exam_records):
    user, category, post = exam_records
    client = Client()
    client.force_login(user)
    data = {
        'title': post.title,
        'text': post.text,
        'category': category.pk,
        'pub_date': '2025-01-01T12:00',
        'location': '',
    }
    edit_url = reverse('blog:edit_post', args=[post.pk])
    detail_url = reverse('blog:post_detail', args=[post.pk])
    assert client.post(edit_url, data).status_code == 302
    post.refresh_from_db()
    assert not post.is_published
    assert client.get(detail_url).status_code == 200
    assert Client().get(detail_url).status_code == 404
    data['is_published'] = 'on'
    assert client.post(edit_url, data).status_code == 302
    post.refresh_from_db()
    assert post.is_published
    assert Client().get(detail_url).status_code == 200


def test_annotated_helper_accepts_related_manager_and_public_toggle(
        exam_records):
    user, category, post = exam_records
    post.is_published = False
    post.save()
    assert list(public_posts(category.posts)) == []
    private = list(posts_with_details(user.posts, published_only=False))
    assert [p.pk for p in private] == [post.pk]
    assert private[0].comment_count == 0
    assert list(posts_with_details(user.posts, published_only=True)) == []


def test_annotated_order_exactly_matches_model(exam_records):
    user, category, post = exam_records
    second = Post.objects.create(
        title='Same date',
        text='Text',
        author=user,
        category=category,
        pub_date=post.pub_date,
    )
    query = posts_with_details()
    assert tuple(query.query.order_by) == tuple(Post._meta.ordering)
    assert list(query.values_list('pk', flat=True)) == [second.pk, post.pk]


def test_all_domain_models_and_safe_user_admin_registered():
    for model in (Category, Location, Post, Comment):
        assert model in admin.site._registry
    assert isinstance(admin.site._registry[get_user_model()], UserAdmin)


def test_foreign_key_delete_behaviour(exam_records):
    user, category, post = exam_records
    location = Location.objects.create(name='Optional')
    post.location = location
    post.save()
    comment = Comment.objects.create(post=post, author=user, text='Comment')
    for model in (Post, Comment):
        for field in model._meta.fields:
            if isinstance(field, models.ForeignKey):
                expected = (models.SET_NULL if field.name
                            in ('category', 'location') else models.CASCADE)
                assert field.remote_field.on_delete is expected
    location.delete()
    category.delete()
    post.refresh_from_db()
    assert post.location_id is None and post.category_id is None
    user.delete()
    assert not Post.objects.filter(pk=post.pk).exists()
    assert not Comment.objects.filter(pk=comment.pk).exists()


def test_username_supports_dot_plus_and_at(exam_records):
    user = exam_records[0]
    user.username = 'exam.user+test@example'
    user.save()
    url = reverse('blog:profile', args=[user.username])
    assert resolve(url).kwargs['username'] == user.username
    assert Client().get(url).status_code == 200


def test_assets_are_discoverable_outside_static_named_folder():
    for name in ('img/logo.png', 'img/fav/favicon.ico',
                 'css/bootstrap.min.css'):
        path = finders.find(name)
        assert path and 'assets' in str(path)


def test_comments_oldest_first_without_author_queries(
        exam_records, django_assert_num_queries):
    user, _, post = exam_records
    first = Comment.objects.create(post=post, author=user, text='First')
    second = Comment.objects.create(post=post, author=user, text='Second')
    with django_assert_num_queries(1):
        comments = [(c.pk, c.author.username)
                    for c in post.comments.select_related('author')]
    assert [pk for pk, _ in comments] == [first.pk, second.pk]
