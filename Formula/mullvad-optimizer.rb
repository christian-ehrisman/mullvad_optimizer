# Homebrew formula for mullvad-optimizer, following
# https://docs.brew.sh/Python-for-Formula-Authors (application, not library:
# installed into its own virtualenv with all dependencies vendored as resources).
#
# Before publishing:
#   1. Publish the sdist to PyPI (`uv build && uv publish`).
#   2. Fill in `url`/`sha256` for the release tarball.
#   3. Regenerate the resource blocks: `brew update-python-resources mullvad-optimizer`
class MullvadOptimizer < Formula
  include Language::Python::Virtualenv

  desc "Find and select the fastest Mullvad VPN relays"
  homepage "https://github.com/cehrisman/mullvad-optimizer"
  url "https://files.pythonhosted.org/packages/source/m/mullvad-optimizer/mullvad_optimizer-0.1.0.tar.gz"
  sha256 "PUT_SDIST_SHA256_HERE"
  license "MIT"

  depends_on "python@3.13"

  # Runtime dependencies (typer, rich, httpx, icmplib and their transitive
  # deps). Placeholder versions — regenerate with `brew update-python-resources`.
  resource "anyio" do
    url "https://files.pythonhosted.org/packages/source/a/anyio/anyio-4.9.0.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "certifi" do
    url "https://files.pythonhosted.org/packages/source/c/certifi/certifi-2025.6.15.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "click" do
    url "https://files.pythonhosted.org/packages/source/c/click/click-8.2.1.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "h11" do
    url "https://files.pythonhosted.org/packages/source/h/h11/h11-0.16.0.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "httpcore" do
    url "https://files.pythonhosted.org/packages/source/h/httpcore/httpcore-1.0.9.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "httpx" do
    url "https://files.pythonhosted.org/packages/source/h/httpx/httpx-0.28.1.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "icmplib" do
    url "https://files.pythonhosted.org/packages/source/i/icmplib/icmplib-3.0.4.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "idna" do
    url "https://files.pythonhosted.org/packages/source/i/idna/idna-3.10.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "markdown-it-py" do
    url "https://files.pythonhosted.org/packages/source/m/markdown-it-py/markdown_it_py-3.0.0.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "mdurl" do
    url "https://files.pythonhosted.org/packages/source/m/mdurl/mdurl-0.1.2.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "pygments" do
    url "https://files.pythonhosted.org/packages/source/p/pygments/pygments-2.19.1.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "rich" do
    url "https://files.pythonhosted.org/packages/source/r/rich/rich-14.0.0.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "shellingham" do
    url "https://files.pythonhosted.org/packages/source/s/shellingham/shellingham-1.5.4.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "sniffio" do
    url "https://files.pythonhosted.org/packages/source/s/sniffio/sniffio-1.3.1.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "typer" do
    url "https://files.pythonhosted.org/packages/source/t/typer/typer-0.16.0.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  resource "typing-extensions" do
    url "https://files.pythonhosted.org/packages/source/t/typing-extensions/typing_extensions-4.14.0.tar.gz"
    sha256 "PUT_SHA256_HERE"
  end

  def install
    virtualenv_install_with_resources
  end

  def caveats
    <<~EOS
      mullvad-optimizer requires the Mullvad VPN app/CLI:
        https://mullvad.net/download
      Verify your setup with: mvopt doctor
    EOS
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/mullvad-optimizer --version")
    assert_match version.to_s, shell_output("#{bin}/mvopt --version")
    # Exercises config loading and the renderer without network or the daemon.
    system bin/"mvopt", "config", "path"
  end
end
