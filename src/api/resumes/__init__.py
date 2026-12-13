"""A person's resumes: the one writer of every resume table.

`revisions` saves, renames, re-texts and deletes resumes, keeping each
replaced one as a revision; `text_versions` stores a resume's text as
ordered, immutable parts; `uploads` receives a PDF in verified parts and
saves it as a resume once the worker has read it; `attachment` names the
file a resume is attached under. Routes and the upload handler call these;
none writes a resume table itself.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
