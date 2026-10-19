# The Anime Scout

An anime recommendation engine: tell it an anime you love and it finds others you're likely to enjoy.

Ever finished an anime and thought to yourself - "I want to watch that exact anime again, except with different characters and a different story."? Well, I have! So I built this.

**Live app:** https://statxsphere-anime-explore-8o50xg.streamlit.app/

## What's in here

* **EDA** - [Anime Recommendation System.ipynb](Anime%20Recommendation%20System.ipynb) cleans the MyAnimeList data and looks at how ratings, popularity, episode counts, mediums and genres relate to each other.
* **AniMap** - an interactive treemap of anime, split by medium, then genre, then title. Box size is popularity (members) and colour is rating. The app shows the best rated ones with sidebar filters, and the full map is in [AniMap.ipynb](https://nbviewer.jupyter.org/github/statxsphere/anime/blob/master/AniMap.ipynb).
* **Anime Scout** - item-based collaborative filtering. I built a user x anime rating matrix, normalised each user's ratings, and used cosine similarity between anime to find the closest matches. The working is in [Recommendations Using Collaborative Filtering.ipynb](Recommendations%20Using%20Collaborative%20Filtering.ipynb).

The app itself is `explore.py`.

## Running it locally

```
pip install -r requirements.txt
streamlit run explore.py
```

The similarity matrix is too big for the repo (about 500 MB), so the app downloads it the first time you scout an anime. That first search takes a little while.

## Data

The data is from [Kaggle](https://www.kaggle.com/azathoth42/myanimelist), which was scraped from [MyAnimeList](https://myanimelist.net). A huge thank you to both!

## What I'd improve

1. Data - use a fresher dataset scraped from MAL instead of a static one.
2. Modelling - mix in content based recommendations alongside collaborative filtering.
3. Deployment - the data size makes the free hosting slow, it could do with a better setup.

More of my projects are at [statxsphere.github.io](https://statxsphere.github.io/#projects).

Dattebayo!
