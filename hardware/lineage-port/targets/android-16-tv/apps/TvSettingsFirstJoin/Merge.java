// Rebuild only the first dex. Keep the original outer class and every unrelated class.
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.instruction.*;
import com.android.tools.smali.dexlib2.iface.reference.*;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.nio.file.*;
import java.util.*;

public final class Merge {
    private static final String BASE =
            "Lcom/android/tv/settings/connectivity/setup/ConnectState$ConnectToWifiFragment";

    private static boolean selected(String name) {
        return name.equals(BASE + ";") || name.startsWith(BASE + "$");
    }

    private static DexBackedDexFile read(String name) throws Exception {
        return new DexBackedDexFile(null, Files.readAllBytes(Path.of(name)));
    }

    private static boolean matches(Map<String, ClassDef> defs, MethodReference ref) {
        String name = ref.getDefiningClass();
        while (name != null && !name.startsWith("Landroid/") && !name.startsWith("Ljava/")) {
            ClassDef cls = defs.get(name);
            if (cls == null) return false;
            for (Method method : cls.getMethods()) {
                if (method.getName().equals(ref.getName()) &&
                        method.getParameterTypes().equals(ref.getParameterTypes()) &&
                        method.getReturnType().equals(ref.getReturnType())) {
                    return true;
                }
            }
            name = cls.getSuperclass();
        }
        return !Objects.equals(name, "Ljava/lang/Object;");
    }

    public static void main(String[] args) throws Exception {
        DexBackedDexFile base = read(args[0]);
        DexBackedDexFile update = read(args[1]);
        Map<String, ClassDef> merged = new HashMap<>();
        DexPool pool = new DexPool(base.getOpcodes());
        int removed = 0, added = 0, checked = 0;
        for (ClassDef cls : base.getClasses()) {
            if (selected(cls.getType())) {
                removed++;
            } else {
                merged.put(cls.getType(), cls);
                pool.internClass(cls);
            }
        }
        if (removed != 4) throw new IllegalStateException("Unexpected number of original classes " + removed);
        for (ClassDef cls : update.getClasses()) {
            if (!selected(cls.getType())) throw new IllegalStateException("Foreign class " + cls.getType());
            if (merged.put(cls.getType(), cls) != null) throw new IllegalStateException("Duplicate class");
            pool.internClass(cls);
            added++;
        }
        if (!merged.containsKey(BASE + ";")) throw new IllegalStateException("Missing fragment");
        for (ClassDef cls : read(args[2]).getClasses()) merged.put(cls.getType(), cls);
        for (ClassDef cls : update.getClasses()) {
            for (Method method : cls.getMethods()) {
                if (method.getImplementation() == null) continue;
                for (Instruction insn : method.getImplementation().getInstructions()) {
                    if (!(insn instanceof ReferenceInstruction)) continue;
                    Reference ref = ((ReferenceInstruction) insn).getReference();
                    if (!(ref instanceof MethodReference)) continue;
                    MethodReference target = (MethodReference) ref;
                    if (!target.getDefiningClass().startsWith("Lcom/")
                            && !target.getDefiningClass().startsWith("Landroidx/")) continue;
                    if (!matches(merged, target)) throw new IllegalStateException("Broken call " + target);
                    checked++;
                }
            }
        }
        FileDataStore out = new FileDataStore(Path.of(args[3]).toFile());
        try { pool.writeTo(out); } finally { out.close(); }
        if (read(args[3]).getClasses().size() != base.getClasses().size() - removed + added)
            throw new IllegalStateException("Unexpected class count");
        System.out.println("Replaced " + removed + " fragment classes with " + added
                + ". Checked " + checked + " app/AndroidX method links.");
    }
}
