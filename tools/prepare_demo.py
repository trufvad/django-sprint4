"""Create isolated exam data without touching the normal database."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
from datetime import timedelta

ROOT = Path(__file__).resolve().parents[1]


def configure(directory):
    directory = directory.resolve()
    if directory == ROOT or ROOT in directory.parents:
        raise ValueError('Demo data and credentials must be outside the repo.')
    directory.mkdir(parents=True, exist_ok=True)
    os.environ['DJANGO_SETTINGS_MODULE'] = 'blogicum.settings'
    os.environ['DJANGO_DB_PATH'] = str(directory / 'demo.sqlite3')
    os.environ['DJANGO_MEDIA_ROOT'] = str(directory / 'media')
    os.environ['DJANGO_EMAIL_PATH'] = str(directory / 'sent_emails')
    sys.path.insert(0, str(ROOT / 'blogicum'))
    import django
    django.setup()
    return directory


def create_users():
    from django.contrib.auth import get_user_model

    model = get_user_model()
    users, credentials = {}, []
    for role, username in (
        ('author', 'demo_author'),
        ('reader', 'demo_reader'),
        ('admin', 'demo_admin'),
    ):
        password = secrets.token_urlsafe(18)
        create = model.objects.create_superuser if role == 'admin' else (
            model.objects.create_user)
        users[role] = create(
            username,
            f'{username}@example.com',
            password,
            first_name='Демонстрация',
            last_name=role,
        )
        credentials.append(f'{username}: {password}')
    return users, credentials


def create_posts(users):
    from django.utils import timezone
    from blog.models import Category, Location, Post

    now = timezone.now()
    category = Category.objects.create(title='Демонстрация',
                                       slug='demo-public',
                                       description='Проверка проекта')
    hidden = Category.objects.create(title='Скрытая категория',
                                     slug='demo-hidden',
                                     is_published=False)
    location = Location.objects.create(name='Москва')
    posts = []
    for number in range(25):
        title = f'DEMO: публикация {number + 1:02d}'
        posts.append(
            Post.objects.create(
                title=title,
                text=f'Текст демонстрационной публикации {number + 1}.',
                author=users['author'],
                category=category,
                location=location if number else None,
                pub_date=now - timedelta(hours=1, minutes=number),
            ))
    for title, options in (
        ('DEMO: снят с публикации', {
            'is_published': False
        }),
        ('DEMO: отложенный пост', {
            'pub_date': now + timedelta(days=365)
        }),
        ('DEMO: категория скрыта', {
            'category': hidden
        }),
    ):
        data = dict(author=users['author'],
                    category=category,
                    pub_date=now - timedelta(hours=2),
                    text=title)
        data.update(options)
        Post.objects.create(title=title, **data)
    other = Post.objects.create(
        title='DEMO: пост второго пользователя',
        text='Проверка чужих прав.',
        author=users['reader'],
        category=category,
        pub_date=now - timedelta(hours=1, minutes=30),
    )
    return posts, other


def add_image_and_comments(users, post):
    import io
    from PIL import Image
    from django.core.files.base import ContentFile
    from blog.models import Comment

    buffer = io.BytesIO()
    Image.new('RGB', (320, 160), '#87cefa').save(buffer, format='PNG')
    post.image.save('exam-demo.png', ContentFile(buffer.getvalue()), save=True)
    for author, text in (
        (users['reader'], 'Первый комментарий второго пользователя.'),
        (users['author'], 'Ответ автора публикации.'),
        (users['reader'], 'Ещё один комментарий для счётчика.'),
    ):
        Comment.objects.create(post=post, author=author, text=text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    directory = configure(parser.parse_args().directory)
    db_path = directory / 'demo.sqlite3'
    if db_path.exists():
        print(
            'Existing demo database preserved; no passwords or data changed.')
        return
    from django.core.management import call_command
    from django.db import transaction
    from django.urls import reverse

    call_command('migrate', interactive=False, verbosity=0)
    with transaction.atomic():
        users, credentials = create_users()
        posts, other = create_posts(users)
        add_image_and_comments(users, posts[0])
    (directory / 'credentials.txt').write_text(
        'Локальные тестовые аккаунты. Не публиковать и не включать в Git.\n'
        + '\n'.join(credentials) + '\n',
        encoding='utf-8')
    manifest = {
        'directory': str(directory),
        'database': str(db_path),
        'credentials': str(directory / 'credentials.txt'),
        'users': {
            role: user.username
            for role, user in users.items()
        },
        'image_post_id': posts[0].pk,
        'other_post_id': other.pk,
        'urls': {
            'home': reverse('blog:index'),
            'login': reverse('login'),
            'admin': reverse('admin:index'),
            'profile': reverse('blog:profile',
                               args=[users['author'].username]),
            'category': reverse('blog:category_posts', args=['demo-public']),
            'image_post': reverse('blog:post_detail', args=[posts[0].pk]),
            'other_post': reverse('blog:post_detail', args=[other.pk]),
        },
    }
    (directory / 'manifest.json').write_text(json.dumps(manifest,
                                                        ensure_ascii=False,
                                                        indent=2),
                                             encoding='utf-8')
    print('Demo created. Passwords are in the private credentials.txt only.')


if __name__ == '__main__':
    main()
