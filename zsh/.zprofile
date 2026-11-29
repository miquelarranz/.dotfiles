if [[ "$OSTYPE" == darwin* ]]; then
  [ -x /opt/homebrew/bin/brew ] && eval "$(/opt/homebrew/bin/brew shellenv)"

  # Setting PATH for Python 3.13
  # The original version is saved in .zprofile.pysave
  [ -d /Library/Frameworks/Python.framework/Versions/3.13/bin ] && \
    PATH="/Library/Frameworks/Python.framework/Versions/3.13/bin:${PATH}"
  export PATH
fi
