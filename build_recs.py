import os
import json
import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize
from sklearn.decomposition import TruncatedSVD
from sklearn.cluster import KMeans

K = 30
OUT = 'docs/data'
IMG_PREFIX = 'https://cdn.myanimelist.net/images/anime/'


def load_data():
    anime = pd.read_csv('cache/anime.csv')
    anime = anime.sort_values('members', ascending=False).reset_index(drop=True)
    for c in ['english', 'synonyms', 'genres', 'themes', 'demographic', 'studios', 'tags', 'synopsis', 'season']:
        anime[c] = anime[c].fillna('')
    ratings = pd.read_csv('cache/ratings_sample.csv.gz')
    return anime, ratings


def split_pipes(x):
    return [t for t in x.split('|') if t]


def pipe_tfidf(col):
    vec = TfidfVectorizer(tokenizer=split_pipes, lowercase=False, token_pattern=None, min_df=2)
    return vec.fit_transform(col)


# content features: synopsis words, detailed tags, MAL genres/themes/demographic and studios.
# each block gets its own weight, so X @ X.T is a weighted sum of four cosine similarities
CONTENT_WEIGHTS = {'synopsis': 0.3, 'tags': 0.3, 'genres': 0.3, 'studios': 0.1}


def content_features(anime):
    blocks = {}
    blocks['synopsis'] = TfidfVectorizer(stop_words='english', min_df=3, max_df=0.4, sublinear_tf=True,
                                         max_features=40000).fit_transform(anime.synopsis)
    blocks['tags'] = pipe_tfidf(anime.tags)
    blocks['genres'] = pipe_tfidf(anime.genres + '|' + anime.themes + '|' + anime.demographic)
    blocks['studios'] = pipe_tfidf(anime.studios)
    X = sparse.hstack([np.sqrt(CONTENT_WEIGHTS[b]) * normalize(blocks[b]) for b in CONTENT_WEIGHTS])
    return X.tocsr()


def block_sim(A, B, rows=2000):
    out = np.zeros((A.shape[0], B.shape[0]), dtype='float32')
    for s in range(0, A.shape[0], rows):
        out[s:s + rows] = (A[s:s + rows] @ B.T).toarray()
    return out


def split_users(ratings):
    users = ratings.user_id.unique()
    rng = np.random.default_rng(42)
    rng.shuffle(users)
    n = len(users)
    return users[:int(0.8 * n)], users[int(0.8 * n):int(0.9 * n)], users[int(0.9 * n):]


def cf_similarity(anime, ratings):
    # like the old notebook, compare each rating to that user's own average.
    # a user "liked" an anime if they rated it at or above their average,
    # and two anime are similar if the same people liked them (cosine).
    # I tried the old centred-ratings cosine too, this did much better (see README)
    r = ratings[ratings.rating >= ratings.groupby('user_id').rating.transform('mean')]
    pos = pd.Series(anime.index, index=anime.mal_id)
    users = pd.Series(range(r.user_id.nunique()), index=r.user_id.unique())
    rows = pos[r.mal_id].values
    cols = users[r.user_id].values
    L = sparse.csr_matrix((np.ones(len(r)), (rows, cols)), shape=(len(anime), len(users)))
    sim = block_sim(normalize(L), normalize(L))
    n_likes = np.asarray(L.sum(axis=1)).ravel()
    return sim, n_likes


def old_cf_similarity(anime, ratings):
    # the 2021 version, only kept to compare against: centre and scale each user's
    # ratings, then cosine between anime
    r = ratings.copy()
    g = r.groupby('user_id').rating
    r['norm'] = (r.rating - g.transform('mean')) / (g.transform('max') - g.transform('min'))
    r = r[r.norm.notna()]
    pos = pd.Series(anime.index, index=anime.mal_id)
    users = pd.Series(range(r.user_id.nunique()), index=r.user_id.unique())
    M = sparse.csr_matrix((r.norm.values, (pos[r.mal_id].values, users[r.user_id].values)),
                          shape=(len(anime), len(users)))
    return block_sim(normalize(M), normalize(M))


def quality_prior(anime):
    pop = np.log(anime.members).rank(pct=True)
    score = anime.score.fillna(anime.score.median()).rank(pct=True)
    return (0.5 * pop + 0.5 * score).values.astype('float32')


def top_k(S, k=K, rows=2000):
    idx = np.zeros((S.shape[0], k), dtype=int)
    val = np.zeros((S.shape[0], k), dtype='float32')
    for s in range(0, S.shape[0], rows):
        part = S[s:s + rows].copy()
        part[np.arange(len(part)), np.arange(s, s + len(part))] = -np.inf
        i = np.argpartition(-part, k, axis=1)[:, :k]
        v = np.take_along_axis(part, i, axis=1)
        order = np.argsort(-v, axis=1)
        idx[s:s + rows] = np.take_along_axis(i, order, axis=1)
        val[s:s + rows] = np.take_along_axis(v, order, axis=1)
    return idx, val


def hybrid(C, F, prior, w):
    return w[0] * C + w[1] * F + w[2] * prior[None, :]


# ---- evaluation ----

def make_cases(anime, ratings, users, n_picks, seed=0):
    # liked = rated 8 or more. hide 20% of each user's liked list, use the rest (or a few of them) as picks
    pos = pd.Series(anime.index, index=anime.mal_id)
    liked = ratings[ratings.user_id.isin(users) & (ratings.rating >= 8)]
    rng = np.random.default_rng(seed)
    cases = []
    for u, grp in liked.groupby('user_id'):
        items = pos[grp.mal_id].values
        if len(items) < 5:
            continue
        rng.shuffle(items)
        n_hide = max(1, int(round(0.2 * len(items))))
        hidden = items[:n_hide]
        picks = items[n_hide:]
        if n_picks:
            picks = picks[:n_picks]
        cases.append((picks, hidden))
    return cases


def neighbour_matrix(idx, val, n):
    rows = np.repeat(np.arange(n), idx.shape[1])
    return sparse.csr_matrix((np.maximum(val.ravel(), 0), (rows, idx.ravel())), shape=(n, n))


def evaluate(cases, N, prior, franchise, new_only=False, one_per_franchise=False, at=10):
    # N is the neighbour matrix, or None for the popularity baseline
    n = len(prior)
    hits, recalls, used = 0, 0.0, 0
    for s in range(0, len(cases), 1000):
        batch = cases[s:s + 1000]
        P = sparse.lil_matrix((len(batch), n))
        for i, (picks, hidden) in enumerate(batch):
            P[i, picks] = 1
        if N is None:
            scores = np.tile(prior, (len(batch), 1))
        else:
            scores = (P.tocsr() @ N).toarray() + 1e-6 * prior[None, :]
        for i, (picks, hidden) in enumerate(batch):
            sc = scores[i]
            sc[picks] = -np.inf
            if new_only:
                seen = np.isin(franchise, franchise[picks])
                sc[seen] = -np.inf
                hidden = hidden[~np.isin(franchise[hidden], franchise[picks])]
                if len(hidden) == 0:
                    continue
            if one_per_franchise:
                # same as the site: only the best anime from each franchise is shown
                order = np.argpartition(-sc, 300)[:300]
                order = order[np.argsort(-sc[order])]
                top = order[np.unique(franchise[order], return_index=True)[1]]
                top = top[np.argsort(-sc[top])][:at]
            else:
                top = np.argpartition(-sc, at)[:at]
            got = len(set(top) & set(hidden))
            hits += got > 0
            recalls += got / min(at, len(hidden))
            used += 1
    return round(hits / used, 4), round(recalls / used, 4), used


def run_eval(cases, models, prior, franchise):
    table = {}
    for name in models:
        N, one_per_franchise = models[name]
        table[name] = {}
        for new_only in [False, True]:
            hr, rec, used = evaluate(cases, N, prior, franchise, new_only, one_per_franchise)
            table[name]['new' if new_only else 'all'] = {'hit_rate': hr, 'recall': rec, 'users': used}
    return table


# ---- taste groups ----

def taste_groups(anime, X, n_groups=20):
    svd = TruncatedSVD(n_components=60, random_state=42).fit_transform(X)
    svd = normalize(svd)
    km = KMeans(n_clusters=n_groups, n_init=10, random_state=42).fit(svd)
    anime['group'] = km.labels_

    # name each group after the genres/themes that are most over-represented in it
    tokens = (anime.genres + '|' + anime.themes + '|' + anime.demographic).apply(split_pipes)
    overall = pd.Series([t for ts in tokens for t in ts]).value_counts() / len(anime)
    groups = []
    for g in range(n_groups):
        members = anime[anime.group == g]
        share = pd.Series([t for ts in tokens[members.index] for t in ts]).value_counts() / len(members)
        share = share[share >= 0.25]
        lift = (share / overall[share.index]) * np.sqrt(share)
        name = ' · '.join(lift.sort_values(ascending=False).index[:2])
        groups.append({'name': name, 'size': len(members), 'top': members.title.head(3).tolist()})
    return groups


def sanity_check(anime, idx, names):
    examples = {}
    for name in names:
        i = anime.index[anime.title == name][0]
        examples[name] = anime.title[idx[i, :10]].tolist()
        print('\n' + name + ':', ', '.join(examples[name]).encode('ascii', 'replace').decode())
    return examples


def genre_coherence(anime, idx):
    g = anime.genres.apply(lambda x: set(split_pipes(x)))

    def jac(a, b):
        return len(a & b) / len(a | b) if (a | b) else 0

    rng = np.random.default_rng(1)
    near = np.mean([jac(g[i], g[j]) for i in range(0, len(anime), 7) for j in idx[i, :10]])
    rand = np.mean([jac(g[i], g[j]) for i, j in rng.integers(0, len(anime), (20000, 2))])
    return round(near, 3), round(rand, 3)


# ---- site data ----

def vocab(col):
    counts = pd.Series([t for x in col for t in split_pipes(x)]).value_counts()
    return counts.index.tolist()


def short_alts(x):
    alts = [a.strip() for a in x.split(',') if 0 < len(a.strip()) <= 40]
    return ' | '.join(alts[:3])


def write_site(anime, idx, val, fans, groups, stats):
    os.makedirs(OUT, exist_ok=True)
    genres = vocab(anime.genres)
    themes = vocab(anime.themes)
    demos = vocab(anime.demographic)
    studios = vocab(anime.studios)
    gpos = {g: i for i, g in enumerate(genres)}
    tpos = {t: i for i, t in enumerate(themes)}
    dpos = {d: i for i, d in enumerate(demos)}
    spos = {s: i for i, s in enumerate(studios)}
    head = pd.Series(anime.index, index=anime.mal_id)

    rows = []
    for i, a in anime.iterrows():
        img = a.image_url if isinstance(a.image_url, str) else ''
        rows.append([
            int(a.mal_id), a.title, a.english if a.english != a.title else '', short_alts(a.synonyms),
            a.type, None if pd.isna(a.year) else int(a.year), a.season,
            None if pd.isna(a.episodes) else int(a.episodes),
            None if pd.isna(a.score) else float(a.score), int(a.members),
            [gpos[t] for t in split_pipes(a.genres)], [tpos[t] for t in split_pipes(a.themes)],
            dpos[a.demographic] if a.demographic else None, [spos[t] for t in split_pipes(a.studios)],
            img.replace(IMG_PREFIX, ''), int(a.group), int(head[a.franchise]),
        ])
    cols = ['mal_id', 'title', 'english', 'alt', 'type', 'year', 'season', 'episodes', 'score', 'members',
            'genres', 'themes', 'demographic', 'studios', 'img', 'group', 'franchise']
    data = {'cols': cols, 'genres': genres, 'themes': themes, 'demographics': demos, 'studios': studios,
            'groups': groups, 'img_prefix': IMG_PREFIX, 'rows': rows}
    json.dump(data, open(OUT + '/anime.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))

    # neighbours: for anime i, a flat list of [j, score x 1000, 1 if it came mostly from fans' ratings]
    recs = []
    for i in range(len(anime)):
        flat = []
        for j, v, f in zip(idx[i], val[i], fans[i]):
            flat += [int(j), int(round(v * 1000)), int(f)]
        recs.append(flat)
    json.dump(recs, open(OUT + '/recs.json', 'w'), separators=(',', ':'))
    json.dump(stats, open(OUT + '/stats.json', 'w'), indent=1)


def main():
    anime, ratings = load_data()
    print('anime:', len(anime), 'ratings:', len(ratings), 'users:', ratings.user_id.nunique())
    franchise = pd.Series(anime.index, index=anime.mal_id)[anime.franchise].values

    X = content_features(anime)
    C = block_sim(X, X)
    print('content done')

    train, val_users, test = split_users(ratings)
    F, n_likes = cf_similarity(anime, ratings[ratings.user_id.isin(train)])
    print('cf done, anime liked by 50+ people in the sample:', (n_likes >= 50).sum())
    prior = quality_prior(anime)

    # pick the hybrid weights on validation users, then report on separate test users
    val_cases = make_cases(anime, ratings, val_users, 3, seed=1)
    grid = []
    for wc in [0.05, 0.1, 0.2, 0.3]:
        for wp in [0.15, 0.3, 0.5, 0.8]:
            w = (wc, round(1 - wc, 2), wp)
            idx, val = top_k(hybrid(C, F, prior, w))
            N = neighbour_matrix(idx, val, len(anime))
            hr = evaluate(val_cases, N, prior, franchise)[0] + evaluate(val_cases, N, prior, franchise, True)[0]
            print('weights', w, 'val hit rates summed', round(hr, 4))
            grid.append((round(hr / 2, 4), w))
    # more popularity always scores a little better on this test, but then the lists drift
    # towards the same few big shows. so anything within 1 point of the best counts as a tie,
    # and I take the tie that leans least on popularity
    top = max(g[0] for g in grid)
    ties = [g[1] for g in grid if g[0] >= top - 0.01]
    best_w = sorted(ties, key=lambda w: (w[2], -w[0]))[0]
    print('best weights', best_w)

    idx_c, val_c = top_k(C)
    idx_f, val_f = top_k(F)
    idx_o, val_o = top_k(old_cf_similarity(anime, ratings[ratings.user_id.isin(train)]))
    idx, val = top_k(hybrid(C, F, prior, best_w))
    # mark the half of all neighbours with the strongest fan overlap as "same fans"
    Fn = np.take_along_axis(F, idx, axis=1)
    fans = Fn >= np.median(Fn)

    N = neighbour_matrix(idx, val, len(anime))
    models = {'popularity': (None, False),
              'popularity_one_per_franchise': (None, True),
              'content': (neighbour_matrix(idx_c, val_c, len(anime)), False),
              'old_collaborative': (neighbour_matrix(idx_o, val_o, len(anime)), False),
              'collaborative': (neighbour_matrix(idx_f, val_f, len(anime)), False),
              'hybrid': (N, False),
              'hybrid_one_per_franchise': (N, True)}
    pop_prior = np.log(anime.members.values).astype('float32')
    results = {}
    for n_picks in [3, None]:
        cases = make_cases(anime, ratings, test, n_picks, seed=2)
        key = '3_picks' if n_picks else 'all_liked'
        results[key] = run_eval(cases, models, pop_prior, franchise)
        print(key, json.dumps(results[key], indent=1))

    near, rand = genre_coherence(anime, idx)
    print('genre overlap with top 10 neighbours:', near, 'random pairs:', rand)
    examples = sanity_check(anime, idx, ['Cowboy Bebop', 'Steins;Gate', 'K-On!', 'Mushishi', 'Sousou no Frieren',
                                         'Death Note', 'Kimi no Na wa.', 'Haikyuu!!', 'Made in Abyss', 'Shirobako'])

    groups = taste_groups(anime, X)
    for g in groups:
        print(g)

    stats = {'anime': len(anime), 'ratings': int(len(ratings)), 'users': int(ratings.user_id.nunique()),
             'train_users': len(train), 'test_users': len(test), 'weights': best_w,
             'content_weights': CONTENT_WEIGHTS, 'k': K, 'eval': results,
             'validation_grid': grid, 'genre_overlap': {'neighbours': near, 'random': rand}, 'examples': examples}
    write_site(anime, idx, val, fans, groups, stats)
    print('written to', OUT)


if __name__ == '__main__':
    main()
