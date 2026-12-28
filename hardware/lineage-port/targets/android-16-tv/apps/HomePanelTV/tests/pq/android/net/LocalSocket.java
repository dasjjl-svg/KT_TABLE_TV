package android.net;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
public final class LocalSocket implements AutoCloseable {
    public void connect(LocalSocketAddress addr) throws IOException {
        throw new IOException("Host test stub socket");
    }
    public void setSoTimeout(int ms) {}
    public Credentials getPeerCredentials() { return new Credentials(); }
    public InputStream getInputStream() throws IOException { throw new IOException(); }
    public OutputStream getOutputStream() throws IOException { throw new IOException(); }
    @Override public void close() throws IOException {}
}
