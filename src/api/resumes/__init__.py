"""A person's resumes: the one writer of every resume table.

`revisions` saves, renames, re-texts and deletes resumes, keeping each
replaced one as a revision; `text_versions` stores a resume's text as
ordered, immutable parts; `uploads` receives a PDF in verified parts and
saves it as a resume once the worker has read it; `attachment` names the
file a resume is attached under. Routes and the upload handler call these;
none writes a resume table itself.

`attachment` and `text_versions` are the public modules, which assisted
apply reads; the resume routes and the upload handler are the package's
interfaces (docs/agents/layers.md, "Public modules").

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
