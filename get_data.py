import os
import re
import ast
import time
import json
import numpy as np
import pandas as pd
import requests

# Everything raw goes in cache/ (not in git). Run this again and it picks up where it stopped.
CACHE = 'cache'
MAL_URL = 'https://huggingface.co/datasets/lyfesan/myanimelist-top-anime-dataset/resolve/main/mal_top_anime_dataset.csv'
USERS_URL = 'https://huggingface.co/datasets/mramazan/User-Animelist-Dataset/resolve/main/'
ANILIST_URL = 'https://graphql.anilist.co'

MIN_MEMBERS = 1000
KEEP_TYPES = ['TV', 'Movie', 'OVA', 'ONA', 'Special', 'TV Special']

# ratings.npy is 148M rows of (user, anime, rating) as int32, sorted by user.
# I only take a few evenly spaced slices of it instead of the whole 1.8 GB.
N_CHUNKS = 8
CHUNK_ROWS = 3000000
NPY_HEADER = 128
NPY_ROWS = 148170496


def download(url, path):
    if os.path.exists(path):
        return path
    print('downloading', url)
    r = requests.get(url, stream=True, timeout=60)
    r.raise_for_status()
    with open(path + '.part', 'wb') as f:
        for block in r.iter_content(1 << 20):
            f.write(block)
    os.replace(path + '.part', path)
    return path


def get_ratings_sample():
    os.makedirs(CACHE + '/ratings', exist_ok=True)
    step = NPY_ROWS // N_CHUNKS
    parts = []
    for i in range(N_CHUNKS):
        path = '{}/ratings/chunk{}.npy'.format(CACHE, i)
        if not os.path.exists(path):
            start = NPY_HEADER + 12 * (i * step)
            end = start + 12 * CHUNK_ROWS - 1
            print('ratings chunk', i)
            r = requests.get(USERS_URL + 'ratings.npy', headers={'Range': 'bytes={}-{}'.format(start, end)}, timeout=120)
            r.raise_for_status()
            arr = np.frombuffer(r.content, dtype='<i4').reshape(-1, 3)
            np.save(path, arr)
            time.sleep(1)
        arr = np.load(path)
        # the first and last user of a slice are probably cut off, so drop them
        arr = arr[(arr[:, 0] != arr[0, 0]) & (arr[:, 0] != arr[-1, 0])]
        parts.append(arr)
    ratings = pd.DataFrame(np.vstack(parts), columns=['user_id', 'item', 'rating'])
    return ratings


def clean_list(x):
    if pd.isna(x) or x == 'add some':
        return ''
    return '|'.join([s.strip() for s in str(x).split(',') if s.strip()])


def get_year(row):
    if isinstance(row['Premiered'], str) and row['Premiered'] != '?':
        return int(row['Premiered'][-4:])
    y = re.search(r'\d{4}', str(row['Aired']))
    return int(y.group()) if y else None


def load_mal():
    anime = pd.read_csv(download(MAL_URL, CACHE + '/mal_top_anime_dataset.csv'))
    anime['mal_id'] = anime['URL'].str.extract(r'anime/(\d+)')[0].astype(int)
    anime['members'] = pd.to_numeric(anime['Members'].astype(str).str.replace(',', ''), errors='coerce')
    anime = anime[(anime.members >= MIN_MEMBERS) & (anime.Type.isin(KEEP_TYPES))]
    anime = anime[anime.Status != 'Not yet aired']
    # this is meant to be public, so no hentai
    anime = anime[~anime.Genres.fillna('').str.contains('Hentai') & ~anime.Rating.fillna('').str.startswith('Rx')]

    df = pd.DataFrame()
    df['mal_id'] = anime.mal_id
    df['title'] = anime.Title
    df['english'] = anime.English.fillna('')
    df['synonyms'] = anime.Synonyms.fillna('')
    df['type'] = anime.Type
    df['episodes'] = pd.to_numeric(anime.Episodes, errors='coerce')
    df['status'] = anime.Status
    df['year'] = anime.apply(get_year, axis=1)
    df['season'] = anime.Premiered.fillna('?').apply(lambda x: x.split(' ')[0] if x != '?' else '')
    df['genres'] = anime.Genres.apply(clean_list)
    df['themes'] = anime.Themes.apply(clean_list)
    df['demographic'] = anime.Demographic.fillna('')
    df['studios'] = anime.Studios.apply(clean_list)
    df['source'] = anime.Source.fillna('')
    df['rating'] = anime.Rating.fillna('')
    df['score'] = pd.to_numeric(anime.Score, errors='coerce')
    df['members'] = anime.members.astype(int)
    df['favorites'] = pd.to_numeric(anime.Favorites.astype(str).str.replace(',', ''), errors='coerce')
    return df.reset_index(drop=True)


def load_user_animes():
    items = pd.read_csv(download(USERS_URL + 'animes.csv', CACHE + '/animes.csv'))
    items['mal_id'] = items['mal_url'].str.extract(r'anime/(\d+)')[0].astype(int)
    items = items.rename(columns={'animeID': 'item', 'genres_detailed': 'tags'})
    items['tags'] = items['tags'].fillna('[]').apply(lambda x: '|'.join(ast.literal_eval(x)))
    return items[['item', 'mal_id', 'image_url', 'sequel', 'tags']]


QUERY = '''
query ($ids: [Int]) {
  Page(page: 1, perPage: 50) {
    media(type: ANIME, idMal_in: $ids) {
      idMal
      description(asHtml: false)
      coverImage { large }
      relations { edges { relationType node { idMal type } } }
    }
  }
}
'''


def anilist_batch(ids):
    # AniList allows 30 requests a minute right now, so wait 2.2s between calls
    for attempt in range(6):
        try:
            r = requests.post(ANILIST_URL, json={'query': QUERY, 'variables': {'ids': ids}}, timeout=60)
        except requests.RequestException as e:
            print('network error, retrying', e)
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code == 429:
            wait = int(r.headers.get('Retry-After', 60)) + 1
            print('rate limited, waiting', wait)
            time.sleep(wait)
            continue
        if r.status_code != 200:
            print('error', r.status_code, 'retrying')
            time.sleep(10 * (attempt + 1))
            continue
        time.sleep(2.2)
        return r.json()['data']['Page']['media']
    raise Exception('anilist kept failing, run again later')


def get_anilist(mal_ids):
    os.makedirs(CACHE + '/anilist', exist_ok=True)
    mal_ids = sorted(mal_ids)
    out = []
    for i in range(0, len(mal_ids), 50):
        ids = mal_ids[i:i + 50]
        path = '{}/anilist/{}_{}.json'.format(CACHE, ids[0], ids[-1])
        if os.path.exists(path):
            media = json.load(open(path, encoding='utf-8'))
        else:
            print('anilist', i, 'of', len(mal_ids))
            media = anilist_batch(ids)
            json.dump(media, open(path, 'w', encoding='utf-8'))
        out += media
    return out


def clean_synopsis(text):
    if not text:
        return ''
    text = text.replace('<br>', ' ').replace('<i>', '').replace('</i>', '').replace('<b>', '').replace('</b>', '')
    text = re.sub(r'\(Source:[^)]*\)', '', text)
    return re.sub(r'\s+', ' ', text).strip()


# relation types that mean "same franchise"
SAME_SHOW = ['SEQUEL', 'PREQUEL', 'PARENT', 'SIDE_STORY', 'SPIN_OFF', 'ALTERNATIVE', 'SUMMARY', 'COMPILATION']


def find_franchises(anime, media):
    parent = {m: m for m in anime.mal_id}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for m in media:
        if m['idMal'] not in parent:
            continue
        for e in m['relations']['edges']:
            other = e['node']['idMal']
            if e['relationType'] in SAME_SHOW and e['node']['type'] == 'ANIME' and other in parent:
                parent[root(other)] = root(m['idMal'])

    # name each franchise after its most popular entry
    anime['root'] = anime.mal_id.apply(root)
    top = anime.sort_values('members', ascending=False).drop_duplicates('root').set_index('root')['mal_id']
    return anime['root'].map(top)


def main():
    os.makedirs(CACHE, exist_ok=True)
    anime = load_mal()
    print('anime with', MIN_MEMBERS, '+ members:', len(anime))

    items = load_user_animes()
    anime = anime.merge(items, on='mal_id', how='left')

    media = get_anilist(anime.mal_id.tolist())
    al = pd.DataFrame([{'mal_id': m['idMal'], 'synopsis': clean_synopsis(m['description']),
                        'cover': m['coverImage']['large']} for m in media]).drop_duplicates('mal_id')
    anime = anime.merge(al, on='mal_id', how='left')
    anime['image_url'] = anime['image_url'].fillna(anime['cover'])
    anime['synopsis'] = anime['synopsis'].fillna('')
    anime['tags'] = anime['tags'].fillna('')
    anime['franchise'] = find_franchises(anime, media)
    anime = anime.drop(columns=['cover', 'root'])
    anime.to_csv(CACHE + '/anime.csv', index=False)
    print('with synopsis:', (anime.synopsis != '').sum(), 'with ratings data:', anime.item.notna().sum())

    ratings = get_ratings_sample()
    ratings = ratings.merge(items[['item', 'mal_id']], on='item')
    ratings = ratings[ratings.mal_id.isin(anime.mal_id)][['user_id', 'mal_id', 'rating']]
    ratings.to_csv(CACHE + '/ratings_sample.csv.gz', index=False)
    print('ratings:', len(ratings), 'users:', ratings.user_id.nunique())


if __name__ == '__main__':
    main()
