# -*- coding: utf-8 -*-
"""Экраны мини-аппа `/play/`.

Работают и на обычном сайте, и внутри Telegram: Telegram здесь только
оболочка. Вход — только аккаунтом сайта (вход через Telegram запрещён,
ст. 13.55 КоАП), гость может играть везде, где не нужен зачёт.
"""
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from game import config as game_config
from game import daily as daily_mod
from game.models import GameResult, make_code

from . import challenge as ch
from . import cutoff as cutoff_mod
from . import foodcourt as fc
from . import reminders as reminders_mod
from . import shift as shift_mod
from .framing import telegram_frame_ok
from .links import route_start_param, share_link, telegram_share


@telegram_frame_ok
def home(request):
    """Главная мини-аппа: вызов дня с серией и плитки форматов.

    Открытие по ссылке `t.me/<бот>?startapp=s_КОД` Telegram превращает в
    `/play/?tgWebAppStartParam=s_КОД` — такой вход сразу ведём на экран.
    """
    target = route_start_param(request.GET.get('tgWebAppStartParam', ''))
    if target:
        return redirect(target)
    streak = daily_mod.streak_for(request.user) if request.user.is_authenticated else None
    return render(request, 'play/home.html', {
        'is_play_home': True,
        'streak': streak,
        'seo_title': 'Weconomics: играть',
    })


@telegram_frame_ok
@require_http_methods(['GET', 'POST'])
def challenge(request, code):
    """«Побей мой результат»: из обычного раунда — набор на те же вопросы."""
    result = get_object_or_404(GameResult.objects.select_related('user'), code=code)
    if request.method == 'POST':
        author = request.user if request.user.is_authenticated else None
        gset = ch.challenge_for(result, author)
        if gset is None:
            raise Http404('Из этого раунда вызов не собрать')
        return redirect(reverse('play:challenge', args=[code]) + '?set=' + gset.code)
    gset = None
    set_code = request.GET.get('set', '')
    if set_code:
        gset = ch.GameSet.objects.filter(
            code=set_code, filter_snapshot__challenge_of=result.code).first()
    link = text = tg = ''
    if gset is not None:
        link = share_link(request, 's', gset.code)
        text = 'Я набрал %s в Wecon Rush. Те же вопросы — сможешь больше?' % result.score
        tg = telegram_share(link, text)
    return render(request, 'play/challenge.html', {
        'result': result,
        'mode_title': game_config.MODES.get(result.mode, {}).get('title', result.mode),
        'possible': result.game_set_id is None and bool(result.question_outcomes),
        'gset': gset, 'link': link, 'share_text': text, 'tg_share': tg,
        'seo_title': 'Вызов в Wecon Rush',
    })


@telegram_frame_ok
@require_http_methods(['GET', 'POST'])
def mistakes(request):
    """«Мои ошибки»: вопросы, где ошибся за неделю, — набором на сутки."""
    if not request.user.is_authenticated:
        return render(request, 'play/mistakes.html', {'guest': True})
    found = ch.recent_mistakes(request.user)
    if request.method == 'POST':
        mode = request.POST.get('mode', '')
        if mode not in found:
            return redirect('play:mistakes')
        gset = ch.mistakes_set(request.user, mode, found[mode])
        return redirect(reverse('game:set_page', args=[gset.code]) + '?auto=1')
    rows = [{'mode': m, 'title': game_config.MODES[m]['title'], 'n': len(ids)}
            for m, ids in found.items()]
    return render(request, 'play/mistakes.html', {'rows': rows,
                                                   'seo_title': 'Мои ошибки'})


# ---------------------------------------------------------------- проходной

@telegram_frame_ok
@require_http_methods(['GET', 'POST'])
def cutoff(request):
    """«Угадай проходной»: прогноз до приказа, наш прогноз — после своего."""
    from problems.models import CutoffGuess

    contest = cutoff_mod.CONTESTS[cutoff_mod.CURRENT]
    open_now = cutoff_mod.is_open(contest)
    mine = {}
    if request.user.is_authenticated:
        mine = {g.grade: g.value for g in CutoffGuess.objects.filter(
            user=request.user, contest=contest.code)}
    error = ''
    if request.method == 'POST':
        if not request.user.is_authenticated:
            return redirect(reverse('login') + '?next=' + reverse('play:cutoff'))
        if not open_now:
            error = 'Приём прогнозов закрыт.'
        else:
            try:
                grade = int(request.POST.get('grade', ''))
                value = int(request.POST.get('value', ''))
            except ValueError:
                grade = value = None
            if grade not in contest.grades or value is None or not 0 <= value <= contest.max_value:
                error = 'Укажи класс и балл от 0 до %s.' % contest.max_value
            else:
                CutoffGuess.objects.update_or_create(
                    user=request.user, contest=contest.code, grade=grade,
                    defaults={'value': value})
                return redirect(reverse('play:cutoff') + '?g=%s' % grade)
    years, rows = cutoff_mod.past_rows(contest)
    try:
        sel = int(request.GET.get('g', '') or 0)
    except ValueError:
        sel = 0
    if sel not in contest.grades:
        sel = next(iter(mine), contest.grades[0])
    for r in rows:
        r['mine'] = mine.get(r['grade'])
        r['ours'] = contest.our_forecast.get(r['grade']) if r['mine'] is not None else None
        r['actual'] = contest.actual.get(r['grade'])
    board = cutoff_mod.leaderboard(contest, sel) if contest.actual else []
    return render(request, 'play/cutoff.html', {
        'contest': contest, 'open_now': open_now, 'years': years, 'rows': rows,
        'sel': sel, 'mine': mine, 'error': error, 'board': board,
        'seo_title': 'Угадай проходной',
    })


@telegram_frame_ok
def chances(request):
    """«Оцени шансы»: свой балл против проходных прошлых лет."""
    result = None
    grade = score = None
    try:
        grade = int(request.GET.get('grade', '') or 0)
        score = int(request.GET.get('score', '') or -1)
    except ValueError:
        pass
    if grade in (9, 10, 11) and score is not None and 0 <= score <= 100:
        result = cutoff_mod.chances(score, grade)
    return render(request, 'play/chances.html', {
        'result': result, 'grade': grade, 'score': score if result else '',
        'grades': (9, 10, 11), 'source': cutoff_mod.MOSCOW_SOURCE,
        'seo_title': 'Оцени шансы на регион',
    })


@telegram_frame_ok
def shift(request):
    """«Покажи сдвиг»: проверка в браузере, без зачёта и таблиц."""
    return render(request, 'play/shift.html', {
        'scenarios': shift_mod.SCENARIOS, 'seo_title': 'Покажи сдвиг'})


# ---------------------------------------------------------------- фудкорт

FC_GUEST_SAVES_PER_DAY = 40


def _fc_board(seed, me=None, limit=10):
    """Таблица фестиваля: лучший результат каждого вошедшего по этому seed."""
    from django.db.models import Max
    from problems.models import FoodcourtResult

    rows = (FoodcourtResult.objects.filter(seed=seed, user__isnull=False)
            .values('user', 'user__username').annotate(best=Max('total'))
            .order_by('-best', 'user')[:limit])
    return [{'place': i + 1, 'name': r['user__username'], 'total': r['best'],
             'me': bool(me and me.is_authenticated and r['user'] == me.pk)}
            for i, r in enumerate(rows)]


def _fc_page(request, seed, against=None):
    from django.middleware.csrf import get_token

    login = reverse('login') + '?next=' + request.path
    cfg = {
        'seed': seed, 'daily': fc.daily_seed(), 'csrf': get_token(request),
        'save_url': reverse('play:foodcourt_save'),
        'login_url': login, 'register_url': reverse('register') + '?next=' + request.path,
        'against': None,
    }
    if against is not None:
        cfg['against'] = {'code': against.code, 'total': against.total,
                          'name': against.user.username if against.user else 'Друг'}
    return render(request, 'play/foodcourt.html', {
        'cfg': cfg, 'board': _fc_board(seed, request.user),
        'seo_title': 'Фудкорт: экономическая игра'})


@telegram_frame_ok
def foodcourt(request):
    try:
        seed = int(request.GET.get('seed', '') or fc.daily_seed())
    except ValueError:
        seed = fc.daily_seed()
    if not 1 <= seed <= 10 ** 6:
        seed = fc.daily_seed()
    return _fc_page(request, seed)


@telegram_frame_ok
def foodcourt_challenge(request, code):
    from problems.models import FoodcourtResult

    res = get_object_or_404(FoodcourtResult.objects.select_related('user'), code=code)
    return _fc_page(request, res.seed, against=res)


@require_http_methods(['POST'])
def foodcourt_save(request):
    """Сохранить фестиваль: прибыль пересчитывает сервер по решениям."""
    import json

    from django.http import JsonResponse
    from django.utils import timezone

    from problems.models import FoodcourtResult

    try:
        body = json.loads(request.body.decode('utf-8'))
        seed = int(body.get('seed'))
    except (ValueError, TypeError, AttributeError, UnicodeDecodeError):
        return JsonResponse({'error': 'bad_request'}, status=400)
    decisions = fc.valid_decisions(body.get('decisions'))
    if decisions is None or not 1 <= seed <= 10 ** 6:
        return JsonResponse({'error': 'bad_request'}, status=400)
    user = request.user if request.user.is_authenticated else None
    if user is None:
        # Гостевые записи нужны только для вызова друга — ставим потолок,
        # чтобы скрипт не залил таблицу мусором.
        key = 'play_fc_saves_%s' % timezone.localdate().isoformat()
        n = request.session.get(key, 0)
        if n >= FC_GUEST_SAVES_PER_DAY:
            return JsonResponse({'error': 'too_many'}, status=429)
        request.session[key] = n + 1
    against = None
    if body.get('against'):
        against = FoodcourtResult.objects.filter(code=str(body['against'])[:12], seed=seed).first()
    result = fc.play(seed, decisions)
    code = make_code()
    while FoodcourtResult.objects.filter(code=code).exists():
        code = make_code()
    obj = FoodcourtResult.objects.create(
        code=code, user=user, seed=seed, against=against, decisions=decisions,
        total=result['total'], engine_version=fc.ENGINE_VERSION)
    link = share_link(request, 'fc', obj.code)
    text = 'Я заработал %s монет в Фудкорте Weconomics. Тот же фестиваль — обгонишь?' % obj.total
    return JsonResponse({
        'code': obj.code, 'total': obj.total, 'ranked': user is not None,
        'board': _fc_board(seed, request.user), 'link': link,
        'tg_share': telegram_share(link, text),
    })


# ---------------------------------------------------------------- напоминания

@telegram_frame_ok
@require_http_methods(['GET', 'POST'])
def reminders(request):
    """Включить напоминания и привязать Telegram (привязка — не вход)."""
    import secrets

    from django.conf import settings
    from django.utils import timezone

    from problems.models import PlayReminder
    from vp import bot as vp_bot
    from vp import telegram as vp_tg
    from vp.models import VPTelegramLink, VPTelegramToken

    if not request.user.is_authenticated:
        return render(request, 'play/reminders.html', {'guest': True,
                                                       'seo_title': 'Напоминания'})
    user = request.user
    pref, _ = PlayReminder.objects.get_or_create(user=user)
    tg_on = vp_tg.enabled()
    bot_link = ''
    saved = False
    if request.method == 'POST':
        if request.POST.get('action') == 'link' and tg_on:
            hour_ago = timezone.now() - timezone.timedelta(hours=1)
            if VPTelegramToken.objects.filter(user=user, created_at__gt=hour_ago).count() < 10:
                token = secrets.token_urlsafe(24)
                VPTelegramToken.objects.create(user=user, token_hash=vp_bot.token_hash(token),
                                               slug=reminders_mod.LINK_SLUG)
                bot_link = 'https://t.me/%s?start=%s' % (settings.TELEGRAM_BOT_USERNAME, token)
        else:
            pref.daily = request.POST.get('daily') == '1'
            pref.olympiads = request.POST.get('olympiads') == '1'
            pref.save(update_fields=['daily', 'olympiads', 'updated_at'])
            saved = True
    linked = VPTelegramLink.objects.filter(user=user).exists()
    return render(request, 'play/reminders.html', {
        'pref': pref, 'linked': linked, 'tg_on': tg_on, 'bot_link': bot_link,
        'saved': saved, 'follows': user.olympiad_follows.count(),
        'seo_title': 'Напоминания'})
