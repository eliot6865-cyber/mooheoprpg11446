# Image Asset Policy

## Approved visual direction

The game uses existing, non-AI-created illustrations retrieved from reusable-image catalogues. The approved visual direction is a restrained wuxia manhua / webtoon game-art middle ground:

- NPC portraits: clean hand-drawn linework and soft digital-painting color; mature, composed faces. Female portraits favor refined purple/blue traditional clothing; male portraits favor restrained blue/white/teal clothing. Elder NPCs are searched separately without forcing every elder into the same white-hair/beard design.
- Locations and scene panels: illustrated 2D backgrounds with lived-in ancient Chinese streets, wooden shops, markets, inns, courtyards, and mountain settlements. Avoid ink-wash-only defaults.
- Weapons and ordinary items: one item per image where possible, hand-drawn manhua/webtoon prop art, isolated or plain background, object fully visible. Avoid photorealistic product photography, 3D renders, icons, vectors, and weapon collection sheets.
- Martial-arts manuals and techniques: traditional illustrated sequence diagrams / instructional plates, consistent with the approved reference direction.
- No AI-generated images are introduced.

## Source and reuse filters

The browser image pipeline uses:

1. Openverse, restricted to CC0, CC BY, CC BY-SA, and Public Domain Mark results with commercial reuse allowed.
2. Wikimedia Commons, accepting CC0, CC BY, CC BY-SA, and public-domain / Public Domain Mark metadata.

Non-commercial and no-derivatives licenses are excluded. Results must have HTTPS image, source, and license URLs and adequate image dimensions. Search scoring favors manhua, webtoon, comic, hand-drawn illustration, and 2D game art; it penalizes photography, photorealism, 3D renders, icons, vectors, and collection sheets.

A source credit is displayed in small text beside each image with a link to the source and the license. Creator information is included when supplied by the source. Public-domain works are still credited as a provenance practice.

## Persistence and limitations

Selected image metadata is cached in the browser's local storage under stable NPC/item/location keys so the same subject keeps its selected image on that browser. Images are retrieved from the source provider at runtime; they are not bundled into the repository. A network connection is required for first-time discovery. If no sufficiently relevant, reusable image is found, the UI omits the image instead of substituting an unrelated or unlicensed picture.

The image search result is a candidate selected by metadata and relevance scoring, not a human-curated guarantee of exact visual identity. Review any selected image before promoting it to a fixed bundled asset. Preserve the source page, creator, license name, and license URL with every future bundled asset.

## Scope

This document records image handling only. It does not add game mechanics, alter canonical world rules, or change the free-only deployment requirement.
