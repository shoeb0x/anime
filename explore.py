import pandas as pd
import streamlit as st
import plotly.express as pex


@st.cache_data
def load_animedata():
    return pd.read_csv("data1/finalanime1.zip")


anime = load_animedata()

st.sidebar.title('AniMap Filters:')
ratings = st.sidebar.slider("Rating:", min_value=6.5, max_value=10.0, value=(8.0, 10.0), step=0.01)
episodes1 = st.sidebar.slider("Episodes:", min_value=0, max_value=1818, value=(0, 1818), step=1)
mins = st.sidebar.slider("Mins Per Episode:", min_value=0.0, max_value=170.0, value=(0.0, 170.0), step=0.1)
years = st.sidebar.slider("Year Premiered:", min_value=1940, max_value=2018, value=(1940, 2018), step=1)


@st.cache_data
def set_filter(anime, ratings, episodes1, mins, years):
    try:
        anime = anime[(anime.rating.between(ratings[0], ratings[1]))
                      & (anime.episodes.between(episodes1[0], episodes1[1]))
                      & (anime.duration_min.between(mins[0], mins[1]))
                      & (anime.aired_from_year.between(years[0], years[1]))]
        return anime
    except Exception as e:
        print(e)
        return '''## These filters don't work, please try again!'''


anime = set_filter(anime, ratings, episodes1, mins, years)


def figM(anime):
    try:
        fig = pex.treemap(anime, path=['type', 'genre', 'name'], values='members',
                          color='rating', hover_data=['rating', 'episodes', 'aired_from_year', 'source'],
                          color_continuous_scale='RdBu')
        fig.update_layout(title_text="Which Anime Should You Watch?",
                          font_size=10, autosize=False, width=800, height=500, margin=dict(l=20, r=40, t=100, b=20))
        return fig
    except Exception:
        return '''## These filters don't work, please try again!'''


fig = figM(anime)

st.title("So, what anime should you watch?")
st.write('''I've come up with two complementary methods to help you plan your anime journey out.
''')
st.write('''### Method 1: Interactive AniMap.

The AniMap is designed for people that are new to anime. It's an easy-to-use, interactive way to go through a plethora of anime to help you find the right one to start (or continue) your journey with. Here's how it works:

* The map (below) is divided first by medium of consumption (outer most), and then by genre, and then the individual anime (inner most).
* The size of each box represents the number of members, i.e, the popularity of that label.
* The darkness of shade represents how highly the anime was rated.
* You can zoom in to a category by clicking on it. You can zoom out by clicking the outer label on the top end of the map.
* You can hover over any element to get its details.
* You can open the sidebar to apply filters into your search. Be careful though, some filters can make the page very slow or make the map disappear.
* The map has been filtered down to the best rated anime only, to explore the entire dataset you can head [here](https://nbviewer.jupyter.org/github/statxsphere/anime/blob/master/AniMap.ipynb).
* Navigate through this map to find the kind of anime you feel most like watching.
''')

st.write(fig)


st.write('''### Method 2: The Anime Scout.

The Anime Scout is a simple tool, meant for more cultured Otaku that will give you a list of recommendations based on an anime you already love. You're sure to hit it off with at least one of these.
''')

st.write('''#### How does the Anime Scout work?

* Type the name of an anime you like in the space below.
* Hit the 'Scout Anime!' button, and that's it!

So, what are you waiting for? Let's scout some anime!''')

anime = load_animedata()
x = st.text_input('Tell me an anime you like:')
try:
    anime_name = anime[anime['name'].str.contains(x, case=False)].sort_values(by='members', ascending=False)['name'].iloc[0]
except Exception:
    st.write('This anime is not in the database. Sorry!')
n = st.number_input('How many anime should I scout?', min_value=1, max_value=25, value=10, step=1)


@st.cache_resource
def load_itemsdata():
    items = pd.read_csv('https://www.dropbox.com/s/q7it8067mxk9xl1/items1.csv?dl=1')
    return items


def AnimeScout(x, n):
    try:
        items = load_itemsdata()
        count = 1
        st.write('If you like {}, you may also like:\n'.format(anime_name))
        for item in items.sort_values(by=anime_name, ascending=False)['name'].iloc[1:n + 1]:
            st.write('No. {}: {}'.format(count, item))
            count += 1
    except Exception:
        st.write('Anime named "{}" was not found. Please try again with a different name!'.format(x))
        st.write('''Some tips:

        * Try using the Japanese name. Eg: Yu Yu Hakusho instead of Ghost Fighter.
        * Try using the full name. Eg: Ano Hi Mita Hana instead of AnoHana.
        * Try being mindful of spaces. Eg: Hunter X Hunter instead of HunterXHunter.
        * Try using full forms. Eg: Fullmetal Alchemist instead of FMA.
        * Lastly, not every anime is on the database yet.

        Thank you. Have fun Scouting!''')


if st.button('Scout Anime!'):
    AnimeScout(x, n)
