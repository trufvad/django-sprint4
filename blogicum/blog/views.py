from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from core.constants import POSTS_BY_PAGE
from .forms import CommentForm, PostForm, ProfileForm
from .models import Category, Comment, Post
from .services import accessible_post, posts_with_details, public_posts


def page_for(request, posts):
    page = Paginator(posts, POSTS_BY_PAGE).get_page(request.GET.get('page'))
    page.object_list = [display_post(post) for post in page.object_list]
    return page


def display_post(post):
    # Ready templates always reverse category.slug, even after SET_NULL.
    # This unsaved display value leaves the database relation unchanged.
    if post.category_id is None:
        post.category = Category(
            title='Категория удалена', slug='deleted-category',
            is_published=False
        )
    return post


def index(request):
    return render(request, 'blog/index.html', {
        'page_obj': page_for(request, public_posts()),
    })


def detail_context(post, form=None):
    return {
        'post': display_post(post),
        'form': form if form is not None else CommentForm(),
        'comments': post.comments.select_related('author'),
    }


def post_detail(request, post_id):
    post = accessible_post(request.user, post_id)
    return render(request, 'blog/detail.html', detail_context(post))


def category_posts(request, category_slug):
    category = get_object_or_404(
        Category, slug=category_slug, is_published=True
    )
    return render(request, 'blog/category.html', {
        'page_obj': page_for(
            request, public_posts(category.posts)
        ),
        'category': category,
    })


def profile(request, username):
    author = get_object_or_404(get_user_model(), username=username)
    posts = posts_with_details(
        author.posts, published_only=request.user != author
    )
    return render(request, 'blog/profile.html', {
        'profile': author,
        'page_obj': page_for(request, posts),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def edit_profile(request):
    data = request.POST if request.method == 'POST' else None
    form = ProfileForm(data, instance=request.user)
    if form.is_valid():
        user = form.save()
        return redirect('blog:profile', username=user.username)
    return render(request, 'blog/user.html', {'form': form})


@login_required
@require_http_methods(['GET', 'POST'])
def create_post(request):
    data = request.POST if request.method == 'POST' else None
    form = PostForm(data, request.FILES or None)
    if form.is_valid():
        post = form.save(commit=False)
        post.author = request.user
        post.save()
        return redirect('blog:profile', username=request.user.username)
    return render(request, 'blog/create.html', {'form': form})


@login_required
@require_http_methods(['GET', 'POST'])
def edit_post(request, post_id):
    post = get_object_or_404(Post, pk=post_id)
    if post.author_id != request.user.pk:
        return redirect('blog:post_detail', post_id=post_id)
    data = request.POST if request.method == 'POST' else None
    form = PostForm(data, request.FILES or None, instance=post)
    if form.is_valid():
        form.save()
        return redirect('blog:post_detail', post_id=post_id)
    return render(request, 'blog/create.html', {'form': form})


@login_required
@require_http_methods(['GET', 'POST'])
def delete_post(request, post_id):
    post = get_object_or_404(Post, pk=post_id)
    if post.author_id != request.user.pk:
        return redirect('blog:post_detail', post_id=post_id)
    if request.method == 'POST':
        post.delete()
        return redirect('blog:profile', username=request.user.username)
    return render(request, 'blog/create.html', {
        'form': PostForm(instance=post),
    })


@login_required
@require_POST
def add_comment(request, post_id):
    post = accessible_post(request.user, post_id)
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.post = post
        comment.author = request.user
        comment.save()
        return redirect('blog:post_detail', post_id=post_id)
    return render(request, 'blog/detail.html', detail_context(post, form))


def comment_for(request, post_id, comment_id):
    post = accessible_post(request.user, post_id)
    return get_object_or_404(Comment, pk=comment_id, post=post)


@login_required
@require_http_methods(['GET', 'POST'])
def edit_comment(request, post_id, comment_id):
    comment = comment_for(request, post_id, comment_id)
    if comment.author_id != request.user.pk:
        return redirect('blog:post_detail', post_id=post_id)
    data = request.POST if request.method == 'POST' else None
    form = CommentForm(data, instance=comment)
    if form.is_valid():
        form.save()
        return redirect('blog:post_detail', post_id=post_id)
    return render(request, 'blog/comment.html', {
        'comment': comment, 'form': form,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def delete_comment(request, post_id, comment_id):
    comment = comment_for(request, post_id, comment_id)
    if comment.author_id != request.user.pk:
        return redirect('blog:post_detail', post_id=post_id)
    if request.method == 'POST':
        comment.delete()
        return redirect('blog:post_detail', post_id=post_id)
    return render(request, 'blog/comment.html', {'comment': comment})
