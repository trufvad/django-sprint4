from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .models import Post


def public_condition():
    return Q(
        is_published=True, category__is_published=True,
        pub_date__lte=timezone.now()
    )


def filter_public_posts(posts=None):
    if posts is None:
        posts = Post.objects.all()
    return posts.filter(public_condition())


def posts_with_details(posts=None, published_only=False):
    if posts is None:
        posts = Post.objects.all()
    if published_only:
        posts = filter_public_posts(posts)
    return posts.select_related(
        'author', 'category', 'location'
    ).annotate(comment_count=Count('comments')).order_by(*Post._meta.ordering)


def public_posts(posts=None):
    return posts_with_details(posts, published_only=True)


def accessible_post(user, post_id):
    post = get_object_or_404(posts_with_details(), pk=post_id)
    if post.author_id != user.pk:
        post = get_object_or_404(public_posts(), pk=post_id)
    return post
