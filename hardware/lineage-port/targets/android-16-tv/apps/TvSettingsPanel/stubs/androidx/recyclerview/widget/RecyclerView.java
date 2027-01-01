package androidx.recyclerview.widget;

// Compile-only subset of the adapter ABI in TvSettingsTwoPanel.
public class RecyclerView extends android.view.ViewGroup {
    public abstract static class Adapter {}
    public RecyclerView(android.content.Context context) { super(context); }
    public void setAdapter(Adapter adapter) {}
    @Override protected void onLayout(boolean changed, int l, int t, int r, int b) {}
}
