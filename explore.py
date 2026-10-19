import json
import pandas as pd
import streamlit as st
import plotly.express as pex


@st.cache_data
def load_animedata():
    data = json.load(open('docs/data/anime.json', encoding='utf-8'))
    anime = pd.DataFrame(data['rows'], columns=data['cols'])
    anime['genre'] = anime.genres.apply(lambda g: data['genres'][g[0]] if g else 'Unknown')
    anime['taste_group'] = anime.group.apply(lambda g: data['groups'][g]['name'])
    anime['name'] = anime.title
    anime['episodes'] = anime.episodes.fillna(0)
    return anime


@st.cache_data
def load_recs():
    return json.load(open('docs/data/recs.json'))


anime = load_animedata()
max_eps = int(anime.episodes.max())
min_year, max_year = int(anime.year.min()), int(anime.year.max())

st.sidebar.title('AniMap Filters:')
ratings = st.sidebar.slider("Rating:", min_value=5.0, max_value=10.0, value=(8.0, 10.0), step=0.01)
episodes1 = st.sidebar.slider("Episodes:", min_value=0, max_value=max_eps, value=(0, max_eps), step=1)
years = st.sidebar.slider("Year Premiered:", min_value=min_year, max_value=max_year, value=(min_year, max_year), step=1)


def set_filter(anime, ratings, episodes1, years):
    return anime[(anime.score.between(ratings[0], ratings[1]))
                 & (anime.episodes.between(episodes1[0], episodes1[1]))
                 & (anime.year.between(years[0], years[1]))]


def figM(anime):
    fig = pex.treemap(anime, path=['type', 'genre', 'name'], values='members',
                      color='score', hover_data=['score', 'episodes', 'year', 'taste_group'],
                      color_continuous_scale='RdBu')
    fig.update_layout(title_text="Which Anime Should You Watch?",
                      font_size=10, autosize=False, width=800, height=500, margin=dict(l=20, r=40, t=100, b=20))
    return fig


filtered = set_filter(anime, ratings, episodes1, years)

st.title("So, what anime should you watch?")
st.write('''I've come up with two complementary methods to help you plan your anime journey out.

The newer, faster version of this lives at [statxsphere.github.io/anime](https://statxsphere.github.io/anime/), with a Scout that takes several anime at once.
''')
st.write('''### Method 1: Interactive AniMap.

The AniMap is designed for people that are new to anime. It's an easy-to-use, interactive way to go through a plethora of anime to help you find the right one to start (or continue) your journey with. Here's how it works:

* The map (below) is divided first by medium of consumption (outer most), and then by genre, and then the individual anime (inner most).
* The size of each box represents the number of members, i.e, the popularity of that label.
* The darkness of shade represents how highly the anime was rated.
* You can zoom in to a category by clicking on it. You can zoom out by clicking the outer label on the top end of the map.
* You can hover over any element to get its details.
* You can open the sidebar to apply filters into your search. Wide filters make the map slower.
* Navigate through this map to find the kind of anime you feel most like watching.
''')

if len(filtered) == 0:
    st.write("## These filters don't match any anime, please try again!")
else:
    st.plotly_chart(figM(filtered))


st.write('''### Method 2: The Anime Scout.

The Anime Scout is a simple tool, meant for more cultured Otaku that will give you a list of recommendations based on an anime you already love. You're sure to hit it off with at least one of these.
''')

st.write('''#### How does the Anime Scout work?

* Type the name of an anime you like in the space below.
* Hit the 'Scout Anime!' button, and that's it!

So, what are you waiting for? Let's scout some anime!''')

x = st.text_input('Tell me an anime you like:')
n = st.number_input('How many anime should I scout?', min_value=1, max_value=25, value=10, step=1)


def find_anime(x):
    if not x.strip():
        return None
    found = anime[anime.title.str.contains(x, case=False, regex=False)
                  | anime.english.str.contains(x, case=False, regex=False)
                  | anime.alt.str.contains(x, case=False, regex=False)]
    if len(found) == 0:
        return None
    return found.sort_values(by='members', ascending=False).index[0]


def AnimeScout(x, n):
    i = find_anime(x)
    if i is None:
        st.write('Anime named "{}" was not found. Please try again with a different name!'.format(x))
        st.write('''Some tips:

* Try the Japanese or the English name. Eg: Shingeki no Kyojin or Attack on Titan.
* Try a shorter part of the name. Eg: Frieren.
* Lastly, only anime with 1,000+ members on MyAnimeList are in the database.

Thank you. Have fun Scouting!''')
        return
    recs = load_recs()[i]
    st.write('If you like {}, you may also like:\n'.format(anime.title[i]))
    for count in range(1, int(n) + 1):
        j = recs[(count - 1) * 3]
        st.write('No. {}: {}'.format(count, anime.title[j]))


if st.button('Scout Anime!'):
    AnimeScout(x, n)
