# The site's own photographs

Photographs of homes come from the API: advertisers upload them with their listings. The files
below are the only photographs kept in this repository. They are served from
`public/site-assets/img/` and used on pages that show no listing.

Every one of them is a placeholder taken from the design mockup. They are from Unsplash, under
the Unsplash licence, and the photographers' names are not recorded. Look each one up by its id
before any use beyond development.

| File (each as `-large.webp` and `-thumb.webp`) | Where it is shown | Source | Status |
|---|---|---|---|
| `int-living-plants` | Home page, "How renting works here" | Unsplash `photo-1502672260266-1c1ef2d93688` | placeholder: replace with an owned or licensed image before launch |
| `int-living-blue-sofa` | Page for agents, the example advert | Unsplash `photo-1493809842364-78817add7ffb` | placeholder: replace with an owned or licensed image before launch |
| `int-flat-dining` | Page for agents, the closing panel | Unsplash `photo-1536376072261-38c75010e6c9` | placeholder: replace with an owned or licensed image before launch |

## Replacing one

1. Put the new file in `public/site-assets/img/` in two sizes: 1600 pixels on the long edge
   (`-large.webp`) and 800 pixels (`-thumb.webp`).
2. Change the name where it is used (`src/views/home.ts` or `src/views/agents.ts`) and update
   the table above.
3. Nothing else: the version in the address of every file under `/site-assets/` is worked out
   from the files themselves (`src/lib/assets.ts`), so browsers fetch the new one.

## What is not here

The mockup also used street photographs of real buildings. None of them is in this repository:
they show identifiable homes that are not to let. The photograph at the top of the home page is
the photograph of the newest listing that has one, and the page has a layout of its own for
when there is none.
