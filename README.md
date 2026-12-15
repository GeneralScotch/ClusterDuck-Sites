# ClusterDuck launch sites

Rocket launch sites shared by users of [ClusterDuck](https://github.com/GeneralScotch/ClusterDuck).

**These sites are shared by users and approved by the maintainer, but nobody has measured them.
Check the position, and your permission to fly, with the club or landowner.**

## Using the list

In ClusterDuck, open the Launch site window and choose **Community**. Search by name or by
distance from a place, then add a site to your own list.

The whole list is also in [index.json](index.json), and each site is a file under `sites/`.

## Sharing a site

- **From ClusterDuck:** in the Launch site window, pick your site, press **Share…**, then
  **Upload**. You sign in to GitHub with a short code, once each time you run ClusterDuck.
- **From this page:** [share a launch site](../../issues/new?template=site.yml).
- **To correct or close one:** [change a site](../../issues/new?template=change.yml).

A check runs on every submission and says if anything needs fixing. The maintainer then approves
it, and it appears in the list.

Please do not share a private home or garden, or anywhere you may not share. Everything sent here
is public and stays in the history of this repository.

## What a site holds

| Entry | | |
|---|---|---|
| `key` | needed | short name, lower case letters, digits and hyphens |
| `name` | needed | up to 80 characters |
| `lat`, `lon` | needed | decimal degrees, 6 decimals |
| `country` | needed | two-letter code |
| `note` | | up to 300 characters |
| `pads` | | exact pad positions, `[latitude, longitude]`, within 5 km |
| `club`, `website` | | |
| `ceiling_ft` | | the height flights may reach, in feet |
| `added`, `checked` | needed | dates; `checked` is when the details were last confirmed |
| `submitted_by` | needed | GitHub name |
| `version` | needed | goes up by one with each change |
| `status` | needed | `active` or `closed`; a closed site is kept, not deleted |

## Rules the checks apply

No other listed site within 100 m, no name already used, a position in the country given, not
near a pole, and every box under Agreement ticked.

## For the maintainer

Read the check's comment and look at the map link. To accept a submission, give it the label
`approved`. The site is added, the list rebuilt and the submission closed. To turn one down,
close it.

To edit a file by hand, run `python tools/build_index.py` afterwards. Tests:
`python -m unittest discover -s tests`.

## Licence

The site list and the code are dedicated to the public domain under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). See [LICENSE](LICENSE).
