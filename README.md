# joanbruna.github.io

Source of [joanbruna.github.io](https://joanbruna.github.io), the website of Joan Bruna.

The site is built by GitHub Pages (Jekyll) from the `master` branch. Most content lives in `_data/`:

- `_data/publications.yml`: publications (newest first)
- `_data/news.yml`: news
- `_data/group.yml`: group members
- `_data/teaching.yml`, `_data/talks.yml`: courses and talks

Editing one of these files on GitHub is enough to update the site. To preview locally:

```bash
bundle install
bundle exec jekyll serve
```

Maintenance scripts (publication sync with arXiv and Google Scholar, research map) are in `scripts/`;
see `CLAUDE.md` for the weekly update procedure.
